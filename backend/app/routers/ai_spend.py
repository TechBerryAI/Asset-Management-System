"""AI Spend dashboard: read-only. Every route needs read access to the ai_spend module."""

from __future__ import annotations

import io
from datetime import date

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_read
from app.models.user import User
from app.schemas.ai_spend import (
    AiAlert,
    AiDepartmentRow,
    AiNotCountedRow,
    AiOneTimeRow,
    AiRenewalRow,
    AiSpendSummary,
    AiToolRow,
    AiTrendPoint,
    AiUsageRow,
)
from app.services import ai_spend

router = APIRouter(prefix="/api/ai-spend", tags=["ai-spend"])
reader = require_read("ai_spend")
XLSX_MEDIA = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@router.get("/summary", response_model=AiSpendSummary)
def ai_summary(db: Session = Depends(get_db), _: User = Depends(reader)):
    return ai_spend.summary(db)


@router.get("/by-tool", response_model=list[AiToolRow])
def ai_by_tool(db: Session = Depends(get_db), _: User = Depends(reader)):
    return ai_spend.by_tool(db)


@router.get("/by-department", response_model=list[AiDepartmentRow])
def ai_by_department(db: Session = Depends(get_db), _: User = Depends(reader)):
    return ai_spend.by_department(db)


@router.get("/trend", response_model=list[AiTrendPoint])
def ai_trend(
    months: int = Query(default=12, ge=3, le=24),
    db: Session = Depends(get_db),
    _: User = Depends(reader),
):
    return ai_spend.trend(db, months=months)


@router.get("/renewals", response_model=list[AiRenewalRow])
def ai_renewals(
    within_days: int = Query(default=30, ge=1, le=365),
    db: Session = Depends(get_db),
    _: User = Depends(reader),
):
    return ai_spend.renewals(db, within_days=within_days)


@router.get("/usage", response_model=list[AiUsageRow])
def ai_usage(db: Session = Depends(get_db), _: User = Depends(reader)):
    return ai_spend.usage_plans(db)


@router.get("/one-time", response_model=list[AiOneTimeRow])
def ai_one_time(db: Session = Depends(get_db), _: User = Depends(reader)):
    return ai_spend.one_time_charges(db)


@router.get("/not-counted", response_model=list[AiNotCountedRow])
def ai_not_counted(db: Session = Depends(get_db), _: User = Depends(reader)):
    return ai_spend.not_counted_plans(db)


@router.get("/alerts", response_model=list[AiAlert])
def ai_alerts(db: Session = Depends(get_db), _: User = Depends(reader)):
    return ai_spend.alerts(db)


def _sheet(wb: Workbook, title: str, headers: list[str], rows: list[list], first: bool = False) -> None:
    ws = wb.active if first else wb.create_sheet()
    ws.title = title
    ws.append(headers)
    for row in rows:
        ws.append(row)
        for cell in ws[ws.max_row]:
            if cell.data_type == "f":  # data typed into the app is never a formula
                cell.data_type = "s"
    fill = PatternFill(fill_type="solid", fgColor="C9E7F2")
    for cell in ws[1]:
        cell.font = Font(bold=True, color="1F3F54")
        cell.fill = fill
    for idx, header in enumerate(headers, start=1):
        longest = max([len(str(header))] + [len(str(r[idx - 1] if r[idx - 1] is not None else "")) for r in rows])
        ws.column_dimensions[get_column_letter(idx)].width = min(max(12, longest + 3), 48)
    ws.freeze_panes = "A2"


def _num(value) -> float | None:
    return float(value) if value is not None else None


def _day(value: date | None) -> str:
    return value.isoformat() if value else ""


@router.get("/export")
def ai_export(db: Session = Depends(get_db), _: User = Depends(reader)):
    today = date.today()
    summary = ai_spend.summary(db, today)
    tools = ai_spend.by_tool(db, today)
    departments = ai_spend.by_department(db, today)
    renewals = ai_spend.renewals(db, within_days=30)
    trend = ai_spend.trend(db, today)
    usage = ai_spend.usage_plans(db, today)
    one_time = ai_spend.one_time_charges(db, today)
    not_counted = ai_spend.not_counted_plans(db, today)
    alerts = ai_spend.alerts(db, today)

    wb = Workbook()
    summary_rows: list[list] = [
        ["As of", today.isoformat(), ""],
        ["Active AI tools", summary.active_tools, ""],
        ["Tools added this month", summary.tools_added_this_month, ""],
        ["Active plans", summary.active_plans, ""],
        ["Usage and API plans", summary.usage_plans, ""],
        ["Plans not counted yet (trial, pending, suspended)", summary.not_counted_plans, ""],
        ["Seats bought", summary.seats_bought, ""],
        ["Seats used", summary.seats_used, ""],
        ["Unused seats", summary.unused_seats, ""],
        ["Renewals due in 30 days", summary.renewals_due_30_days, ""],
    ]
    for total in summary.totals:
        summary_rows += [
            [f"Monthly contracted ({total.currency})", _num(total.monthly), total.currency],
            [f"Yearly contracted ({total.currency})", _num(total.annual), total.currency],
            [f"Actual usage this month ({total.currency})", _num(total.usage_this_month), total.currency],
            [
                f"Usage budget not yet reported ({total.currency})",
                _num(total.usage_budget_not_reported),
                total.currency,
            ],
            [f"One-time AI charges this month ({total.currency})", _num(total.one_time_this_month), total.currency],
            [f"One-time AI charges this year ({total.currency})", _num(total.one_time_this_year), total.currency],
            [
                f"Combined total this month: contracted + usage + one-time ({total.currency})",
                _num(total.combined_this_month),
                total.currency,
            ],
            [f"Possible monthly saving ({total.currency})", _num(total.possible_saving_monthly), total.currency],
            [f"Plans without a price ({total.currency})", total.unpriced_plans, total.currency],
        ]
    _sheet(wb, "Summary", ["Measure", "Value", "Currency"], summary_rows, first=True)
    _sheet(
        wb,
        "By tool",
        [
            "Tool",
            "Vendor",
            "Departments",
            "Currency",
            "Plans",
            "Seats bought",
            "Seats used",
            "Unused seats",
            "Monthly contracted",
            "Yearly contracted",
            "Actual usage this month",
            "Possible monthly saving",
            "Next renewal",
            "In use since",
        ],
        [
            [
                t.product_name,
                t.vendor_name or "",
                ", ".join(t.departments),
                t.currency,
                t.plan_count,
                t.seats_bought,
                t.seats_used,
                t.unused_seats,
                _num(t.monthly_cost),
                _num(t.annual_cost),
                _num(t.usage_this_month),
                _num(t.possible_saving_monthly),
                _day(t.next_renewal_date),
                _day(t.onboarded_on),
            ]
            for t in tools
        ],
    )
    _sheet(
        wb,
        "By department",
        [
            "Department",
            "Currency",
            "Tools",
            "Seats bought",
            "Seats used",
            "Monthly contracted",
            "Yearly contracted",
            "Actual usage this month",
        ],
        [
            [
                d.department,
                d.currency,
                d.tool_count,
                d.seats_bought,
                d.seats_used,
                _num(d.monthly_cost),
                _num(d.annual_cost),
                _num(d.usage_this_month),
            ]
            for d in departments
        ],
    )
    _sheet(
        wb,
        "Renewals (30 days)",
        ["Tool", "Plan", "Vendor", "Currency", "Cost per billing cycle", "Renewal date", "Days left", "Auto renew"],
        [
            [
                r.product_name,
                r.plan_name,
                r.vendor_name or "",
                r.currency,
                _num(r.period_cost),
                _day(r.renewal_date),
                r.days_until_renewal,
                "Yes" if r.auto_renew else "No",
            ]
            for r in renewals
        ],
    )
    currencies = sorted({c for p in trend for c in (*p.monthly_by_currency, *p.usage_by_currency, *p.one_time_by_currency)})
    trend_headers = ["Month"]
    for c in currencies:
        trend_headers += [f"Monthly contracted ({c})", f"Actual usage ({c})", f"One-time AI charges ({c})"]
    trend_rows = []
    for p in trend:
        row: list = [p.month]
        for c in currencies:
            row += [_num(p.monthly_by_currency.get(c)), _num(p.usage_by_currency.get(c)), _num(p.one_time_by_currency.get(c))]
        trend_rows.append(row)
    _sheet(wb, "Monthly trend", trend_headers, trend_rows)
    _sheet(
        wb,
        "Usage and API",
        [
            "Tool",
            "Plan",
            "Department",
            "Currency",
            "Status",
            "This month",
            "Last month",
            "Monthly budget",
            "Basis",
            "Over budget",
            "Last month recorded",
        ],
        [
            [
                u.product_name,
                u.plan_name,
                u.department,
                u.currency,
                u.status,
                _num(u.this_month),
                _num(u.last_month),
                _num(u.budget_monthly),
                u.basis,
                "Yes" if u.over_budget else "No",
                u.last_recorded_month or "",
            ]
            for u in usage
        ],
    )
    _sheet(
        wb,
        "One-time charges",
        ["Tool", "Plan", "Vendor", "Department", "Currency", "Amount", "Charged on", "Status"],
        [
            [
                o.product_name,
                o.plan_name,
                o.vendor_name or "",
                o.department,
                o.currency,
                _num(o.amount),
                _day(o.charged_on),
                o.status,
            ]
            for o in one_time
        ],
    )
    _sheet(
        wb,
        "Not counted yet",
        ["Tool", "Plan", "Department", "Status", "Currency", "Monthly cost", "Trial ends", "Renewal date", "Why"],
        [
            [
                n.product_name,
                n.plan_name,
                n.department,
                n.status,
                n.currency,
                _num(n.monthly_cost),
                _day(n.trial_end_date),
                _day(n.renewal_date),
                n.reason,
            ]
            for n in not_counted
        ],
    )
    _sheet(
        wb,
        "Alerts",
        ["Severity", "Type", "Tool", "Plan", "Message"],
        [[a.severity, a.kind, a.product_name, a.plan_name or "", a.message] for a in alerts],
    )
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type=XLSX_MEDIA,
        headers={"Content-Disposition": f'attachment; filename="ai-spend-{today.isoformat()}.xlsx"'},
    )
