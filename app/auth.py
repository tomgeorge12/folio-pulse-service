import os
import secrets

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBasic, HTTPBasicCredentials


_environment = os.getenv("APP_ENV", "development").lower()
_username = os.getenv("APP_USERNAME")
_password = os.getenv("APP_PASSWORD")
_security = HTTPBasic(auto_error=False)

if bool(_username) != bool(_password):
    raise RuntimeError("Set both APP_USERNAME and APP_PASSWORD, or leave both unset.")
if _environment in {"production", "prod"} and not (_username and _password):
    raise RuntimeError("APP_USERNAME and APP_PASSWORD are required when APP_ENV=production.")


def require_app_auth(credentials: HTTPBasicCredentials | None = Depends(_security)) -> None:
    # Local development remains convenient; production requires credentials.
    if not _username or not _password:
        return

    username_ok = credentials is not None and secrets.compare_digest(
        credentials.username.encode("utf-8"), _username.encode("utf-8")
    )
    password_ok = credentials is not None and secrets.compare_digest(
        credentials.password.encode("utf-8"), _password.encode("utf-8")
    )
    if not (username_ok and password_ok):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Basic"},
        )
