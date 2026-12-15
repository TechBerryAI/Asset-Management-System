import uuid

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.core.access import (
    FORBIDDEN_ADMIN,
    FORBIDDEN_IT_ADMIN,
    FORBIDDEN_READ,
    FORBIDDEN_WRITE,
    can_handle_photo_evidence,
    can_read,
    can_write,
    is_admin,
)
from app.core.database import get_db
from app.core.security import decode_access_token
from app.models.user import User
from app.services.sessions import authorize_session

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")


def get_current_user(
    request: Request,
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> User:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    payload = decode_access_token(token)
    if not payload:
        raise credentials_exception
    # Purpose tokens (password reset) are signed with the same key but never log anyone in.
    if payload.get("purpose"):
        raise credentials_exception
    email = payload.get("sub")
    if not email:
        raise credentials_exception
    user = db.query(User).filter(User.email == email).first()
    if not user or not user.is_active:
        raise credentials_exception
    if payload.get("tv", 0) != (user.token_version or 0):
        raise credentials_exception
    try:
        session_id = uuid.UUID(str(payload.get("sid") or ""))
    except ValueError:
        raise credentials_exception
    # List pages reload themselves on a timer. That is not the user doing something.
    slide = request.headers.get("x-session-activity", "").lower() != "background"
    outcome = authorize_session(
        db,
        session_id,
        user.id,
        int(user.token_version or 0),
        slide=slide,
    )
    if outcome == "ok":
        return user
    if outcome == "idle":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Your session expired after a period of inactivity. Sign in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Your session has ended. Sign in again.",
        headers={"WWW-Authenticate": "Bearer"},
    )


def require_admin(current_user: User = Depends(get_current_user)) -> User:
    if not is_admin(current_user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=FORBIDDEN_ADMIN)
    return current_user


def require_it_admin(current_user: User = Depends(get_current_user)) -> User:
    """Photo evidence is for Admin-role accounts and the IT Admin department."""
    if not can_handle_photo_evidence(current_user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=FORBIDDEN_IT_ADMIN)
    return current_user


def require_read(module: str):
    def checker(current_user: User = Depends(get_current_user)) -> User:
        if not can_read(current_user, module):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=FORBIDDEN_READ)
        return current_user

    return checker


def require_write(module: str):
    def checker(current_user: User = Depends(get_current_user)) -> User:
        if not can_write(current_user, module):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=FORBIDDEN_WRITE)
        return current_user

    return checker


def require_read_or_write(read_module: str, *write_modules: str):
    """Read access to read_module, or write access to a module whose forms need its list.

    For example, someone who records assignments must pick from the asset and employee
    lists even without access to those modules' own pages.
    """

    def checker(current_user: User = Depends(get_current_user)) -> User:
        if can_read(current_user, read_module):
            return current_user
        if any(can_write(current_user, module) for module in write_modules):
            return current_user
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=FORBIDDEN_READ)

    return checker


def require_any_write(*modules: str):
    """Write access to at least one of these modules (for example, whoever records
    returns or repairs may take a condition check)."""

    def checker(current_user: User = Depends(get_current_user)) -> User:
        if any(can_write(current_user, module) for module in modules):
            return current_user
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=FORBIDDEN_WRITE)

    return checker
