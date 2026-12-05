import hashlib
import hmac
import logging
import os
import secrets
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response, status
from pwdlib import PasswordHash
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DbSession

from .auth_schemas import (
    AuthMessageResponse,
    ChangePasswordRequest,
    CsrfResponse,
    EmailRequest,
    LoginRequest,
    LoginResponse,
    ProfileUpdateRequest,
    ProfileUpdateResponse,
    RegisterRequest,
    ResetPasswordRequest,
    UserProfileResponse,
    VerifyEmailRequest,
)
from .database import get_db
from .email_sender import EmailDeliveryNotConfigured, send_auth_email
from .models import (
    AuthAttempt,
    EmailVerificationToken,
    PasswordResetToken,
    Session as UserSession,
    User,
    utc_now,
)


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/auth", tags=["authentication"])
password_hasher = PasswordHash.recommended()
dummy_password_hash = password_hasher.hash(secrets.token_urlsafe(32))

SESSION_COOKIE = "folio_pulse_session"
SESSION_TTL = timedelta(days=14)
EMAIL_VERIFY_TTL = timedelta(hours=24)
PASSWORD_RESET_TTL = timedelta(hours=1)


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _normalize_username(username: str) -> str:
    return username.strip().casefold()


def _normalize_email(email: str) -> str:
    return email.strip().casefold()


def _profile(user: User) -> UserProfileResponse:
    return UserProfileResponse(
        id=str(user.id),
        username=user.username,
        email=user.email,
        email_verified=user.email_verified_at is not None,
        pending_email=user.pending_email,
        created_at=user.created_at.isoformat(),
    )


def _check_password(password: str, password_hash: str) -> bool:
    try:
        return password_hasher.verify(password, password_hash)
    except Exception:
        return False


def _require_allowed_origin(request: Request) -> None:
    origin = request.headers.get("origin")
    if origin is None:
        return  # Non-browser clients do not send Origin; browser calls are checked.
    allowed = {
        item.strip().rstrip("/")
        for item in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",")
        if item.strip()
    }
    if origin.rstrip("/") not in allowed:
        raise HTTPException(status_code=403, detail="Request origin is not allowed")


def _consume_rate_limit(
    db: DbSession,
    *,
    action: str,
    identity: str,
    limit: int,
    window: timedelta,
) -> None:
    now = utc_now()
    cutoff = now - window
    key_hash = _sha256(f"{action}:{identity.casefold()}")
    db.execute(delete(AuthAttempt).where(AuthAttempt.attempted_at < now - timedelta(days=1)))
    count = db.scalar(
        select(func.count(AuthAttempt.id)).where(
            AuthAttempt.action == action,
            AuthAttempt.key_hash == key_hash,
            AuthAttempt.attempted_at >= cutoff,
        )
    ) or 0
    if count >= limit:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many attempts. Try again later.",
            headers={"Retry-After": str(int(window.total_seconds()))},
        )
    db.add(AuthAttempt(action=action, key_hash=key_hash, attempted_at=now))
    db.commit()


def _new_email_token(
    db: DbSession,
    user: User,
    *,
    target_email: str,
    expires_in: timedelta = EMAIL_VERIFY_TTL,
) -> str:
    # A newer verification request invalidates older links for this account.
    db.execute(
        update(EmailVerificationToken)
        .where(EmailVerificationToken.user_id == user.id, EmailVerificationToken.used_at.is_(None))
        .values(used_at=utc_now())
    )
    token = secrets.token_urlsafe(32)
    db.add(
        EmailVerificationToken(
            user_id=user.id,
            token_hash=_sha256(token),
            target_email=target_email,
            created_at=utc_now(),
            expires_at=utc_now() + expires_in,
        )
    )
    return token


def _send_verification(recipient: str, token: str) -> None:
    try:
        send_auth_email(recipient=recipient, purpose="verify", token=token)
    except EmailDeliveryNotConfigured as exc:
        raise HTTPException(status_code=503, detail="Account email delivery is not configured") from exc
    except Exception as exc:
        logger.warning("Authentication email delivery failed")
        raise HTTPException(status_code=503, detail="Unable to send account email right now") from exc


def _secure_cookie() -> bool:
    return os.getenv("APP_ENV", "development").strip().lower() in {"production", "prod"}


def _cookie_samesite() -> str:
    # Render serves the frontend and API from separate onrender.com sites.
    # Cross-site fetches require SameSite=None, and browsers require Secure with it.
    return "none" if _secure_cookie() else "lax"


def _create_session(db: DbSession, user: User) -> tuple[UserSession, str, str]:
    session_token = secrets.token_urlsafe(32)
    csrf_token = secrets.token_urlsafe(32)
    expires_at = utc_now() + SESSION_TTL
    session = UserSession(
        user_id=user.id,
        token_hash=_sha256(session_token),
        csrf_token_hash=_sha256(csrf_token),
        created_at=utc_now(),
        expires_at=expires_at,
    )
    db.add(session)
    db.commit()
    return session, session_token, csrf_token


def _set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=SESSION_COOKIE,
        value=token,
        max_age=int(SESSION_TTL.total_seconds()),
        path="/api/v1",
        secure=_secure_cookie(),
        httponly=True,
        samesite=_cookie_samesite(),
    )


def _clear_session_cookie(response: Response) -> None:
    response.delete_cookie(
        key=SESSION_COOKIE,
        path="/api/v1",
        secure=_secure_cookie(),
        httponly=True,
        samesite=_cookie_samesite(),
    )


def get_current_session(
    request: Request, db: DbSession = Depends(get_db)
) -> UserSession:
    raw_token = request.cookies.get(SESSION_COOKIE)
    if not raw_token:
        raise HTTPException(status_code=401, detail="Authentication required")
    session = db.scalar(
        select(UserSession).where(
            UserSession.token_hash == _sha256(raw_token),
            UserSession.revoked_at.is_(None),
            UserSession.expires_at > utc_now(),
        )
    )
    if session is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    return session


def get_current_user(
    session: UserSession = Depends(get_current_session),
    db: DbSession = Depends(get_db),
) -> User:
    user = db.get(User, session.user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=401, detail="Authentication required")
    return user


def _require_csrf(request: Request, session: UserSession) -> None:
    _require_allowed_origin(request)
    submitted = request.headers.get("x-csrf-token", "")
    if not submitted or not hmac.compare_digest(session.csrf_token_hash, _sha256(submitted)):
        raise HTTPException(status_code=403, detail="CSRF validation failed")


def _revoke_sessions(db: DbSession, user_id, except_id=None) -> None:
    statement = update(UserSession).where(
        UserSession.user_id == user_id,
        UserSession.revoked_at.is_(None),
    )
    if except_id is not None:
        statement = statement.where(UserSession.id != except_id)
    db.execute(statement.values(revoked_at=utc_now()))


@router.post("/register", response_model=AuthMessageResponse, status_code=201)
def register(payload: RegisterRequest, request: Request, db: DbSession = Depends(get_db)):
    _require_allowed_origin(request)
    username = payload.username.strip()
    username_normalized = _normalize_username(username)
    email = str(payload.email).strip()
    email_normalized = _normalize_email(email)
    _consume_rate_limit(
        db, action="register", identity=email_normalized, limit=5, window=timedelta(hours=1)
    )
    existing = db.scalar(
        select(User.id).where(
            (User.username_normalized == username_normalized)
            | (User.email_normalized == email_normalized)
            | (User.pending_email_normalized == email_normalized)
        )
    )
    if existing is not None:
        raise HTTPException(status_code=409, detail="A user with this username or email already exists")

    user = User(
        username=username,
        username_normalized=username_normalized,
        email=email,
        email_normalized=email_normalized,
        password_hash=password_hasher.hash(payload.password),
        is_active=True,
        created_at=utc_now(),
    )
    db.add(user)
    try:
        db.flush()
        raw_token = _new_email_token(db, user, target_email=email)
        _send_verification(email, raw_token)
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="A user with this username or email already exists") from exc
    return AuthMessageResponse(message="Verification email sent. Verify your address before signing in.")


@router.post("/verify-email", response_model=AuthMessageResponse)
def verify_email(payload: VerifyEmailRequest, request: Request, db: DbSession = Depends(get_db)):
    _require_allowed_origin(request)
    _consume_rate_limit(
        db, action="verify_email", identity=_sha256(payload.token), limit=10, window=timedelta(minutes=15)
    )
    token = db.scalar(
        select(EmailVerificationToken).where(
            EmailVerificationToken.token_hash == _sha256(payload.token),
            EmailVerificationToken.used_at.is_(None),
            EmailVerificationToken.expires_at > utc_now(),
        )
    )
    if token is None:
        raise HTTPException(status_code=400, detail="Verification link is invalid or expired")
    user = db.get(User, token.user_id)
    if user is None or not user.is_active or not token.target_email:
        raise HTTPException(status_code=400, detail="Verification link is invalid or expired")

    target_normalized = _normalize_email(token.target_email)
    pending_update = user.pending_email_normalized == target_normalized
    current_email_match = user.email_normalized == target_normalized
    if not (pending_update or current_email_match):
        raise HTTPException(status_code=400, detail="Verification link is invalid or expired")
    if pending_update:
        user.email = user.pending_email
        user.email_normalized = user.pending_email_normalized
        user.pending_email = None
        user.pending_email_normalized = None
    user.email_verified_at = utc_now()
    token.used_at = utc_now()
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="This email address is already in use") from exc
    return AuthMessageResponse(message="Email verified. You can now sign in.")


@router.post("/resend-verification", response_model=AuthMessageResponse, status_code=202)
def resend_verification(payload: EmailRequest, request: Request, db: DbSession = Depends(get_db)):
    _require_allowed_origin(request)
    email = str(payload.email).strip()
    email_normalized = _normalize_email(email)
    _consume_rate_limit(
        db, action="resend_verification", identity=email_normalized, limit=5, window=timedelta(hours=1)
    )
    user = db.scalar(
        select(User).where(
            ((User.email_normalized == email_normalized) | (User.pending_email_normalized == email_normalized)),
            User.is_active.is_(True),
        )
    )
    if user is not None and (
        user.email_verified_at is None or user.pending_email_normalized == email_normalized
    ):
        target_email = user.pending_email or user.email
        if target_email:
            raw_token = _new_email_token(db, user, target_email=target_email)
            try:
                _send_verification(target_email, raw_token)
                db.commit()
            except HTTPException:
                db.rollback()
                # Return the same public response to avoid exposing account state.
                logger.warning("Verification email resend failed")
    return AuthMessageResponse(message="If the account needs verification, a message has been sent.")


@router.post("/login", response_model=LoginResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: DbSession = Depends(get_db),
):
    _require_allowed_origin(request)
    username_normalized = _normalize_username(payload.username)
    _consume_rate_limit(
        db, action="login", identity=username_normalized, limit=10, window=timedelta(minutes=15)
    )
    user = db.scalar(select(User).where(User.username_normalized == username_normalized))
    hash_to_check = user.password_hash if user is not None else dummy_password_hash
    valid = _check_password(payload.password, hash_to_check)
    if user is None or not valid or not user.is_active:
        raise HTTPException(status_code=401, detail="Invalid username or password")
    # The migrated legacy account has no email yet and must be able to sign in
    # to complete profile setup. New registrations always have an email.
    if user.email is not None and user.email_verified_at is None:
        raise HTTPException(status_code=401, detail="Invalid username or password")

    existing_cookie = request.cookies.get(SESSION_COOKIE)
    if existing_cookie:
        old_session = db.scalar(
            select(UserSession).where(
                UserSession.token_hash == _sha256(existing_cookie),
                UserSession.revoked_at.is_(None),
            )
        )
        if old_session is not None:
            old_session.revoked_at = utc_now()
    _, raw_session, csrf_token = _create_session(db, user)
    _set_session_cookie(response, raw_session)
    return LoginResponse(user=_profile(user), csrf_token=csrf_token)


@router.post("/logout", response_model=AuthMessageResponse)
def logout(
    request: Request,
    response: Response,
    session: UserSession = Depends(get_current_session),
    db: DbSession = Depends(get_db),
):
    _require_csrf(request, session)
    session.revoked_at = utc_now()
    db.commit()
    _clear_session_cookie(response)
    return AuthMessageResponse(message="Signed out")


@router.get("/me", response_model=UserProfileResponse)
def me(user: User = Depends(get_current_user)):
    return _profile(user)


@router.get("/csrf", response_model=CsrfResponse)
def get_csrf_token(
    session: UserSession = Depends(get_current_session), db: DbSession = Depends(get_db)
):
    # Rotating and returning the token lets a browser app recover CSRF state
    # after a reload without exposing the HttpOnly session cookie.
    token = secrets.token_urlsafe(32)
    session.csrf_token_hash = _sha256(token)
    db.commit()
    return CsrfResponse(csrf_token=token)


@router.patch("/profile", response_model=ProfileUpdateResponse)
def update_profile(
    payload: ProfileUpdateRequest,
    request: Request,
    session: UserSession = Depends(get_current_session),
    user: User = Depends(get_current_user),
    db: DbSession = Depends(get_db),
):
    _require_csrf(request, session)
    if not _check_password(payload.current_password, user.password_hash):
        raise HTTPException(status_code=401, detail="Current password is incorrect")

    message = "Profile updated"
    if payload.username is not None:
        username = payload.username.strip()
        normalized = _normalize_username(username)
        conflict = db.scalar(
            select(User.id).where(User.username_normalized == normalized, User.id != user.id)
        )
        if conflict is not None:
            raise HTTPException(status_code=409, detail="That username is already in use")
        user.username = username
        user.username_normalized = normalized

    if payload.email is not None:
        email = str(payload.email).strip()
        normalized_email = _normalize_email(email)
        if normalized_email != user.email_normalized:
            conflict = db.scalar(
                select(User.id).where(
                    User.id != user.id,
                    (User.email_normalized == normalized_email)
                    | (User.pending_email_normalized == normalized_email),
                )
            )
            if conflict is not None:
                raise HTTPException(status_code=409, detail="That email address is already in use")
            user.pending_email = email
            user.pending_email_normalized = normalized_email
            raw_token = _new_email_token(db, user, target_email=email)
            _send_verification(email, raw_token)
            message = "Profile updated. Verify the new email address to apply the change."
        elif user.pending_email_normalized is not None:
            user.pending_email = None
            user.pending_email_normalized = None
            db.execute(
                update(EmailVerificationToken)
                .where(
                    EmailVerificationToken.user_id == user.id,
                    EmailVerificationToken.used_at.is_(None),
                )
                .values(used_at=utc_now())
            )

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="That username or email address is already in use") from exc
    db.refresh(user)
    return ProfileUpdateResponse(user=_profile(user), message=message)


@router.post("/change-password", response_model=LoginResponse)
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    response: Response,
    session: UserSession = Depends(get_current_session),
    user: User = Depends(get_current_user),
    db: DbSession = Depends(get_db),
):
    _require_csrf(request, session)
    if not _check_password(payload.current_password, user.password_hash):
        raise HTTPException(status_code=401, detail="Current password is incorrect")
    user.password_hash = password_hasher.hash(payload.new_password)
    _revoke_sessions(db, user.id)
    db.flush()
    _, raw_session, csrf_token = _create_session(db, user)
    _set_session_cookie(response, raw_session)
    return LoginResponse(user=_profile(user), csrf_token=csrf_token)


@router.post("/forgot-password", response_model=AuthMessageResponse, status_code=202)
def forgot_password(payload: EmailRequest, request: Request, db: DbSession = Depends(get_db)):
    _require_allowed_origin(request)
    email = str(payload.email).strip()
    normalized = _normalize_email(email)
    _consume_rate_limit(
        db, action="forgot_password", identity=normalized, limit=5, window=timedelta(hours=1)
    )
    user = db.scalar(
        select(User).where(User.email_normalized == normalized, User.is_active.is_(True))
    )
    if user is not None and user.email_verified_at is not None:
        db.execute(
            update(PasswordResetToken)
            .where(
                PasswordResetToken.user_id == user.id,
                PasswordResetToken.used_at.is_(None),
            )
            .values(used_at=utc_now())
        )
        raw_token = secrets.token_urlsafe(32)
        db.add(
            PasswordResetToken(
                user_id=user.id,
                token_hash=_sha256(raw_token),
                created_at=utc_now(),
                expires_at=utc_now() + PASSWORD_RESET_TTL,
            )
        )
        db.commit()
        try:
            send_auth_email(recipient=user.email, purpose="reset", token=raw_token)
        except Exception:
            logger.warning("Password reset email delivery failed")
    return AuthMessageResponse(message="If an account matches that email, reset instructions have been sent.")


@router.post("/reset-password", response_model=AuthMessageResponse)
def reset_password(payload: ResetPasswordRequest, request: Request, db: DbSession = Depends(get_db)):
    _require_allowed_origin(request)
    _consume_rate_limit(
        db, action="reset_password", identity=_sha256(payload.token), limit=10, window=timedelta(minutes=15)
    )
    token = db.scalar(
        select(PasswordResetToken).where(
            PasswordResetToken.token_hash == _sha256(payload.token),
            PasswordResetToken.used_at.is_(None),
            PasswordResetToken.expires_at > utc_now(),
        )
    )
    if token is None:
        raise HTTPException(status_code=400, detail="Password reset link is invalid or expired")
    user = db.get(User, token.user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=400, detail="Password reset link is invalid or expired")
    user.password_hash = password_hasher.hash(payload.new_password)
    db.execute(
        update(PasswordResetToken)
        .where(
            PasswordResetToken.user_id == user.id,
            PasswordResetToken.used_at.is_(None),
        )
        .values(used_at=utc_now())
    )
    _revoke_sessions(db, user.id)
    db.commit()
    return AuthMessageResponse(message="Password reset. You can now sign in.")
