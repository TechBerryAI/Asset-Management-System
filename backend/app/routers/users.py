from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.access import ADMIN_ROLE, USER_ROLE, department_permissions, normalize_department, normalize_permissions
from app.core.database import get_db
from app.core.deps import require_admin
from app.core.identity import normalize_email
from app.core.passwords import password_problem
from app.core.security import hash_password
from app.models.audit import AuditEvent
from app.models.user import User
from app.schemas.user import AuditEventOut, UserCreate, UserListOut, UserUpdate
from app.services import audit

router = APIRouter(prefix="/api/users", tags=["users"])

LAST_ADMIN = "At least one active Admin is required. Make another account Admin first."
OWN_ROLE_OR_STATUS = "You cannot change your own role or status. Ask another Admin to do it."
OWN_DEPARTMENT = "You cannot change your own department. Ask another Admin to do it."
OWN_ACCOUNT_DELETE = "You cannot delete your own account."
ALLOWED_ROLES = {ADMIN_ROLE, USER_ROLE}


def _clean_permissions(raw: dict[str, str] | None) -> dict[str, str]:
    try:
        return normalize_permissions(raw)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


def _parse_department(value: str | None) -> str | None:
    try:
        return normalize_department(value)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


def _parse_role(value: str) -> str:
    role = value.strip()
    if role not in ALLOWED_ROLES:
        raise HTTPException(status_code=400, detail="Role must be Admin or User")
    return role


def _is_active_admin(user: User) -> bool:
    return user.role == ADMIN_ROLE and bool(user.is_active)


def _require_another_active_admin(db: Session, user: User) -> None:
    """Refuse to remove the last active Admin.

    The active Admin rows are locked first, so two Admins removing each other at the
    same moment cannot both succeed and leave nobody in charge.
    """
    others = (
        db.query(User.id)
        .filter(User.role == ADMIN_ROLE, User.is_active.is_(True), User.id != user.id)
        .with_for_update()
        .all()
    )
    if not others:
        raise HTTPException(status_code=400, detail=LAST_ADMIN)


@router.get("", response_model=list[UserListOut])
@router.get("/", response_model=list[UserListOut], include_in_schema=False)
def list_users(
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    return db.query(User).order_by(User.full_name, User.email).all()


@router.post("", response_model=UserListOut, status_code=201)
@router.post("/", response_model=UserListOut, status_code=201, include_in_schema=False)
def create_user(
    body: UserCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    email = normalize_email(str(body.email))
    if db.query(User).filter(func.lower(User.email) == email).first():
        raise HTTPException(status_code=400, detail="Email already exists")
    role = _parse_role(body.role)
    problem = password_problem(body.password, email)
    if problem:
        raise HTTPException(status_code=400, detail=problem)
    department = _parse_department(body.department)
    # An Admin can use every module, so stored permissions only apply to Users.
    # Without explicit permissions a User gets their department's default access.
    if role == ADMIN_ROLE:
        permissions: dict[str, str] = {}
    elif body.permissions is None:
        permissions = department_permissions(department)
    else:
        permissions = _clean_permissions(body.permissions)
    user = User(
        email=email,
        full_name=body.full_name.strip(),
        hashed_password=hash_password(body.password),
        role=role,
        department=department,
        designation=(body.designation or "").strip() or None,
        permissions=permissions,
        is_active=True,
    )
    db.add(user)
    audit.record_event(
        db,
        audit.USER_CREATED,
        target=email,
        details={"role": role, "department": department, "permissions": user.permissions},
    )
    db.commit()
    db.refresh(user)
    return user


@router.put("/{user_id}", response_model=UserListOut)
def update_user(
    user_id: int,
    body: UserUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    data = body.model_dump(exclude_unset=True)
    if "full_name" in data and data["full_name"] is not None:
        data["full_name"] = data["full_name"].strip()
    if data.get("role") is None:
        data.pop("role", None)
    else:
        data["role"] = _parse_role(data["role"])
    if data.get("is_active") is None:
        data.pop("is_active", None)
    if "department" in data:
        data["department"] = _parse_department(data["department"])
    if "designation" in data:
        data["designation"] = (data["designation"] or "").strip() or None

    next_role = data.get("role", user.role)
    next_active = data.get("is_active", user.is_active)
    changes_access = next_role != user.role or next_active != user.is_active

    if changes_access and user.id == current_user.id:
        raise HTTPException(status_code=400, detail=OWN_ROLE_OR_STATUS)
    # The department decides who may place orders and handle photo evidence, so an Admin
    # cannot move themselves into (or out of) one. Another Admin makes the change.
    if "department" in data and data["department"] != user.department and user.id == current_user.id:
        raise HTTPException(status_code=400, detail=OWN_DEPARTMENT)
    if _is_active_admin(user) and not (next_role == ADMIN_ROLE and next_active):
        _require_another_active_admin(db, user)

    if next_role == ADMIN_ROLE:
        data["permissions"] = {}
    elif data.get("permissions") is not None:
        data["permissions"] = _clean_permissions(data["permissions"])
    elif "department" in data and data["department"] != user.department:
        # Moved to another department without choosing access: use that department's defaults.
        data["permissions"] = department_permissions(data["department"])
    else:
        data.pop("permissions", None)
    if user.role == ADMIN_ROLE and next_role != ADMIN_ROLE and "permissions" not in data:
        # A former Admin gets only the access that is chosen for them, none by default.
        data["permissions"] = {}

    before = {
        "full_name": user.full_name,
        "role": user.role,
        "department": user.department,
        "designation": user.designation,
        "is_active": user.is_active,
        "permissions": dict(user.permissions or {}),
    }
    for key, value in data.items():
        setattr(user, key, value)
    after = {
        "full_name": user.full_name,
        "role": user.role,
        "department": user.department,
        "designation": user.designation,
        "is_active": user.is_active,
        "permissions": dict(user.permissions or {}),
    }
    changes = {key: {"from": before[key], "to": after[key]} for key in before if before[key] != after[key]}
    if changes:
        audit.record_event(db, audit.USER_UPDATED, target=user.email, details=changes)
    db.commit()
    db.refresh(user)
    return user


@router.delete("/{user_id}", status_code=204)
def delete_user(
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if user.id == current_user.id:
        raise HTTPException(status_code=400, detail=OWN_ACCOUNT_DELETE)
    if _is_active_admin(user):
        _require_another_active_admin(db, user)
    audit.record_event(db, audit.USER_DELETED, target=user.email, details={"role": user.role})
    db.delete(user)
    db.commit()
    return Response(status_code=204)


@router.get("/activity", response_model=list[AuditEventOut])
def account_activity(
    limit: int = 200,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """Newest account activity first: sign-ins, sign-outs, password and account changes."""
    limit = max(1, min(limit, 1000))
    return db.query(AuditEvent).order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc()).limit(limit).all()
