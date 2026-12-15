from typing import Any

ADMIN_ROLE = "Admin"
USER_ROLE = "User"

MODULES = (
    "dashboard",
    "employees",
    "vendors",
    "assets",
    "assignments",
    "repairs",
    "returns",
    "reports",
    "software",
    "audit",
    "ai_spend",
    "approvals",
    "tickets",
    "invoices",
)

# Modules that only show information. Write access is never granted to them, so a
# "view only" account cannot be given more by mistake.
READ_ONLY_MODULES = frozenset({"audit", "ai_spend"})

# Departments an account can belong to. A department decides the starting access to
# each module and which approval chain / approver pool the account belongs to.
DEPARTMENTS = ("Accounts", "HR", "Operations", "IT Admin")

# The IT team. Placing orders and photo evidence belong to this department only.
IT_ADMIN_DEPARTMENT = "IT Admin"

DEPARTMENT_ACCESS: dict[str, dict[str, str]] = {
    # The IT team: every module, except the two that only show information.
    "IT Admin": {
        "dashboard": "write",
        "assets": "write",
        "invoices": "write",
        "software": "write",
        "ai_spend": "read",
        "assignments": "write",
        "returns": "write",
        "repairs": "write",
        "tickets": "write",
        "employees": "write",
        "vendors": "write",
        "approvals": "write",
        "reports": "write",
        "audit": "read",
    },
    # Finance: sees spending and invoices, raises and decides approvals, never edits stock.
    "Accounts": {
        "dashboard": "read",
        "assets": "read",
        "invoices": "write",
        "software": "read",
        "ai_spend": "read",
        "vendors": "read",
        "approvals": "write",
        "reports": "read",
    },
    # People team: looks after employees and who holds what.
    "HR": {
        "dashboard": "read",
        "employees": "write",
        "assets": "read",
        "assignments": "read",
        "returns": "read",
        "approvals": "write",
    },
    # Day-to-day running of assets, from buying to repair.
    "Operations": {
        "dashboard": "read",
        "assets": "write",
        "invoices": "write",
        "software": "write",
        "assignments": "write",
        "returns": "write",
        "repairs": "write",
        "tickets": "write",
        "employees": "read",
        "vendors": "write",
        "approvals": "write",
        "reports": "read",
    },
}

ACCESS_LEVELS = ("read", "write")
READ_LEVELS = frozenset({"read", "write", "both"})
WRITE_LEVELS = frozenset({"write", "both"})

FORBIDDEN_READ = "You do not have read access to this module."
FORBIDDEN_WRITE = "You do not have write access to this module."
FORBIDDEN_ADMIN = "Admin access required."
FORBIDDEN_IT_ADMIN = "Photo evidence is handled by Admin or IT Admin users only."
FORBIDDEN_PHOTO_RULES = "Only an Admin or an IT Admin can change the photo rules."


def _level(user: Any, module: str) -> str | None:
    permissions = getattr(user, "permissions", None) or {}
    value = permissions.get(module)
    return value if isinstance(value, str) else None


def is_admin(user: Any) -> bool:
    return getattr(user, "role", None) == ADMIN_ROLE


def is_it_admin(user: Any) -> bool:
    """An active member of the IT Admin department, read from the saved account.

    Nothing the browser sends is looked at. The Admin role is separate: see
    `can_handle_photo_evidence` and `can_manage_photo_rules`.
    """
    return bool(getattr(user, "is_active", False)) and getattr(user, "department", None) == IT_ADMIN_DEPARTMENT


def can_handle_photo_evidence(user: Any) -> bool:
    """Who may take, view, verify or override photo evidence, and finish a photo-required step.

    Active Admin-role accounts (full app control) and active IT Admin department members.
    Nothing the browser sends is looked at.
    """
    return bool(getattr(user, "is_active", False)) and (is_admin(user) or is_it_admin(user))


def can_manage_photo_rules(user: Any) -> bool:
    """Who may change the photo rules: an active Admin-role account, or an active IT Admin department member.

    Same people who handle photo evidence. Nothing the browser sends is looked at.
    """
    return can_handle_photo_evidence(user)


def can_read(user: Any, module: str) -> bool:
    if is_admin(user):
        return True
    return _level(user, module) in READ_LEVELS


def can_write(user: Any, module: str) -> bool:
    if is_admin(user):
        return True
    return _level(user, module) in WRITE_LEVELS


def normalize_department(value: str | None) -> str | None:
    """Return the canonical department name, or None for no department."""
    text = (value or "").strip()
    if not text:
        return None
    for name in DEPARTMENTS:
        if name.lower() == text.lower():
            return name
    raise ValueError("Department must be Accounts, HR, Operations or IT Admin")


def department_permissions(department: str | None) -> dict[str, str]:
    return dict(DEPARTMENT_ACCESS.get(department or "", {}))


def normalize_permissions(raw: dict[str, str] | None) -> dict[str, str]:
    if not raw:
        return {}
    cleaned: dict[str, str] = {}
    unknown = [key for key in raw if key not in MODULES]
    if unknown:
        raise ValueError(f"Unknown module: {unknown[0]}")
    for module, level in raw.items():
        if level in (None, "", "none"):
            continue
        if level == "both":
            level = "write"
        if level not in ACCESS_LEVELS:
            raise ValueError(f"Invalid access for {module}")
        if module in READ_ONLY_MODULES:
            level = "read"
        cleaned[module] = level
    return cleaned
