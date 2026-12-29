"""Add employees from the HR spreadsheet (Active Employee.xlsx).

Run on purpose by an Admin, never at startup:

    python -m app.import_employees            # preview only
    python -m app.import_employees --apply    # add the new employees

The spreadsheet only ever adds people. It never changes an employee who is already
in the app: their status, department, location and other details are managed in
the app. The one exception is a missing joining date, which is filled in.
Differences between the sheet and the app are listed so a person can decide.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from openpyxl import load_workbook
from sqlalchemy.orm import Session

from app.core.identity import normalize_email
from app.models.employee import Employee
from app.services.locations import preferred_location

_INVALID_EMAILS = {"", "not yet created", "none", "na", "n/a", "-"}
_DATE_FORMATS = ("%d %b %Y", "%d %B %Y", "%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y")


def default_workbook_path() -> Path:
    backend_dir = Path(__file__).resolve().parents[2]
    repo_root = backend_dir.parent
    for candidate in (
        backend_dir / "data" / "Active Employee.xlsx",
        repo_root / "Active Employee.xlsx",
        backend_dir / "Active Employee.xlsx",
    ):
        if candidate.is_file():
            return candidate
    return backend_dir / "data" / "Active Employee.xlsx"


def _clean(value: object) -> str:
    return " ".join(str(value).split()).strip() if value is not None else ""


def _parse_date(value: object) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = re.sub(r"(\d+)(st|nd|rd|th)", r"\1", _clean(value), flags=re.I)
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _first_email(*values: object) -> str | None:
    for value in values:
        if value is None:
            continue
        for part in re.split(r"[/;,]", str(value)):
            email = normalize_email(part)
            if email in _INVALID_EMAILS or "@" not in email:
                continue
            if email.startswith("@") or email.endswith("@"):
                continue
            return email
    return None


def rows_from_workbook(path: Path) -> list[dict]:
    wb = load_workbook(path, data_only=True)
    ws = wb[wb.sheetnames[0]]
    rows: list[dict] = []
    for raw in ws.iter_rows(min_row=2, values_only=True):
        _, code, name, joining, work_email, personal_email, designation, department, location = raw[:9]
        code_text = _clean(code)
        name_text = _clean(name)
        if not code_text or not name_text:
            continue
        email = _first_email(work_email, personal_email)
        if not email:
            continue
        rows.append(
            {
                "employee_code": code_text[:50],
                "name": name_text[:255],
                "email": email[:255],
                "department": (_clean(department) or "Technical")[:100],
                "designation": (_clean(designation) or "Staff")[:100],
                "location": (preferred_location(location) or "Techberry OFFICE")[:100],
                "joining_date": _parse_date(joining),
                "status": "Active",
            }
        )
    return rows


# Details compared with the app for the preview; the app's values are always kept.
_COMPARED_FIELDS = ("name", "department", "designation", "location")


@dataclass
class ImportPlan:
    workbook: Path | None
    to_add: list[dict] = field(default_factory=list)
    joining_dates: list[tuple[Employee, date]] = field(default_factory=list)
    differences: list[tuple[Employee, str, str, str]] = field(default_factory=list)
    unchanged: int = 0
    skipped: list[str] = field(default_factory=list)

    @property
    def found(self) -> bool:
        return self.workbook is not None


def plan_employee_import(db: Session, path: Path | None = None) -> ImportPlan:
    """Work out what an import would do, without changing anything."""
    workbook = path or default_workbook_path()
    if not workbook.is_file():
        return ImportPlan(workbook=None)

    plan = ImportPlan(workbook=workbook)
    employees = db.query(Employee).all()
    by_code = {e.employee_code.lower(): e for e in employees}
    by_email = {normalize_email(e.email): e for e in employees}
    seen_codes: set[str] = set()
    seen_emails: set[str] = set()

    for row in rows_from_workbook(workbook):
        code_key = row["employee_code"].lower()
        email_key = row["email"].lower()
        label = f"{row['employee_code']} {row['name']}"
        if code_key in seen_codes or email_key in seen_emails:
            plan.skipped.append(f"{label}: appears twice in the sheet")
            continue
        seen_codes.add(code_key)
        seen_emails.add(email_key)

        code_owner = by_code.get(code_key)
        email_owner = by_email.get(email_key)
        if code_owner and email_owner and code_owner.id != email_owner.id:
            plan.skipped.append(
                f"{label}: code belongs to {code_owner.name} but email belongs to {email_owner.name}"
            )
            continue
        match = code_owner or email_owner
        if match is None:
            plan.to_add.append(row)
            continue
        if match.removed_at is not None:
            plan.skipped.append(f"{label}: already removed from the employee register")
            continue

        changed = False
        if match.joining_date is None and row["joining_date"] is not None:
            plan.joining_dates.append((match, row["joining_date"]))
            changed = True
        for key in _COMPARED_FIELDS:
            app_value = _clean(getattr(match, key))
            sheet_value = _clean(row[key])
            if app_value.casefold() != sheet_value.casefold():
                plan.differences.append((match, key, app_value, sheet_value))
        if not changed:
            plan.unchanged += 1
    return plan


def apply_employee_import(db: Session, plan: ImportPlan) -> dict[str, int]:
    """Add the new employees and fill missing joining dates. Nothing else changes."""
    for row in plan.to_add:
        db.add(Employee(**row))
    for employee, joining_date in plan.joining_dates:
        employee.joining_date = joining_date
    if plan.to_add or plan.joining_dates:
        db.commit()
    return {"added": len(plan.to_add), "joining_dates": len(plan.joining_dates)}
