from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from .database import get_db
from .models import Session as UserSession, User, utc_now
from .user_auth import SESSION_COOKIE, _require_csrf, _sha256


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required",
    )


def get_api_user(request: Request, db: DbSession = Depends(get_db)) -> User:
    """Resolve API identity exclusively from the authenticated cookie session."""
    raw_session = request.cookies.get(SESSION_COOKIE)
    if not raw_session:
        raise _unauthorized()

    session = db.scalar(
        select(UserSession).where(
            UserSession.token_hash == _sha256(raw_session),
            UserSession.revoked_at.is_(None),
            UserSession.expires_at > utc_now(),
        )
    )
    if session is None:
        raise _unauthorized()
    if request.method.upper() not in {"GET", "HEAD", "OPTIONS"}:
        _require_csrf(request, session)

    user = db.get(User, session.user_id)
    if user is None or not user.is_active:
        raise _unauthorized()
    return user
