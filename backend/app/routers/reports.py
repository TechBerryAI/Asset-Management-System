import csv
import io
import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any
from xml.sax.saxutils import escape

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import Date, cast, func
from sqlalchemy.orm import Session, joinedload

from app.core.database import get_db
from app.core.deps import require_read
from app.models.asset import Asset, AssetAssignment, AssetRepair, AssignmentMember
from app.models.employee import Employee
from app.models.user import User
from app.models.vendor import Vendor
from app.services.asset_health import LEVEL_LABELS, build_health_map
from app.services.assignment_support import holder_name, team_label
from app.services.labels import format_asset_type_name
from app.services.locations import holder_place

router = APIRouter(prefix="/api/reports", tags=["reports"])

XLSX_MEDIA = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
# Dark ink on brand fill so headings stay readable when a viewer drops cell fills.
HEADER_FILL = "7BAAC9"
HEADER_TEXT = "1F3F54"

def _display_date(value: date | None) -> str:
    if value is None:
        return ""
    return value.strftime("%d/%m/%Y")


ALLOWED_PERIODS = ("all", "daily", "weekly", "monthly", "yearly")
PERIOD_LABELS = {
    "all": "All time",
    "daily": "Daily",
    "weekly": "Weekly",
    "monthly": "Monthly",
    "yearly": "Yearly",
}


def _normalize_period(period: str) -> str:
    value = (period or "all").strip().lower()
    if value not in ALLOWED_PERIODS:
        raise HTTPException(
            status_code=400,
            detail="Invalid period. Use all, daily, weekly, monthly, or yearly.",
        )
    return value


def period_start(period: str, today: date | None = None) -> date | None:
    period = _normalize_period(period)
    today = today or date.today()
    if period == "all":
        return None
    if period == "daily":
        return today
    if period == "weekly":
        return today - timedelta(days=today.weekday())
    if period == "monthly":
        return today.replace(day=1)
    return today.replace(month=1, day=1)


def _filter_period(query, column, period: str):
    start = period_start(period)
    if start is None:
        return query
    return query.filter(column.isnot(None), column >= start)


@dataclass(frozen=True)
class ReportView:
    """The same type, status, and search the reports screen is showing."""

    asset_type: str = ""
    status: str = ""
    q: str = ""

    @property
    def note(self) -> str:
        parts: list[str] = []
        type_name = self.asset_type.strip()
        status_name = self.status.strip()
        term = self.q.strip()
        if type_name:
            parts.append(type_name)
        if status_name:
            parts.append(status_name.replace("_", " "))
        if term:
            parts.append(f'matching "{term}"')
        return ", ".join(parts)


def report_view(
    asset_type: str = Query(""),
    status: str = Query(""),
    q: str = Query(""),
) -> ReportView:
    return ReportView(asset_type=asset_type or "", status=status or "", q=q or "")


def _row_search_values(row: dict) -> list[str]:
    values: list[str] = []
    for key, value in row.items():
        if key == "spec_details":
            if isinstance(value, dict):
                values.extend(str(item) for item in value.values() if item is not None)
            continue
        if isinstance(value, str):
            values.append(value)
    return values


def _matches_search(term: str, values: list[str]) -> bool:
    needle = term.strip().lower()
    if not needle:
        return True
    for value in values:
        raw = value.lower()
        if needle in raw or needle in raw.replace("_", " "):
            return True
    return False


def _apply_view_filters(rows: list[dict], view: ReportView) -> list[dict]:
    """Keep the rows that match the on-screen filters. An empty filter keeps every row."""
    type_name = view.asset_type.strip().casefold()
    status_value = view.status.strip()
    if not type_name and not status_value and not view.q.strip():
        return rows
    matched: list[dict] = []
    for row in rows:
        if type_name and str(row.get("asset_type") or "").strip().casefold() != type_name:
            continue
        if status_value and str(row.get("status") or "").strip() != status_value:
            continue
        if not _matches_search(view.q, _row_search_values(row)):
            continue
        matched.append(row)
    return matched


def _open_assignments(db: Session, asset_ids: list[int]) -> dict[int, AssetAssignment]:
    if not asset_ids:
        return {}
    rows = (
        db.query(AssetAssignment)
        .options(
            joinedload(AssetAssignment.employee),
            joinedload(AssetAssignment.members).joinedload(AssignmentMember.employee),
        )
        .filter(AssetAssignment.asset_id.in_(asset_ids), AssetAssignment.returned_date.is_(None))
        .all()
    )
    return {row.asset_id: row for row in rows}


def _asset_event_date():
    return func.coalesce(Asset.purchase_date, cast(Asset.created_at, Date))


def _report_title(base: str, period: str, when: str | None = None, note: str = "") -> str:
    period = _normalize_period(period)
    title = base if period == "all" else f"{base} ({PERIOD_LABELS[period]})"
    if period != "all" and when:
        title += f", by {when}"
    if note:
        title = f"{title} — {note}"
    return title


def _stem(base: str, period: str) -> str:
    period = _normalize_period(period)
    return base if period == "all" else f"{base}_{period}"


def _cells(values: list[Any]) -> list[str]:
    return ["" if v is None else str(v) for v in values]


def _spec_text(*parts: Any) -> str:
    return " ".join(str(p).strip() for p in parts if p is not None and str(p).strip())


def _ram_cell(spec: Any) -> str:
    if spec is None:
        return ""
    if spec.ram:
        return _spec_text(spec.ram, spec.ram_type)
    if spec.ram_type:
        return _spec_text(spec.storage_capacity, spec.ram_type)
    return ""


def _ssd_cell(spec: Any) -> str:
    if spec is None:
        return ""
    size = spec.storage
    kind = spec.storage_type
    if not size and kind:
        size = spec.storage_capacity
    if size and kind and str(kind).lower() in str(size).lower():
        return str(size).strip()
    return _spec_text(size, kind)


def _generation_cell(spec: Any) -> str:
    if spec is None:
        return ""
    return (spec.generation or "").strip()


def _location_cell(value: str | None) -> str:
    return (value or "").strip()


def _assignment_people(asn: AssetAssignment | None) -> list[Employee]:
    if asn is None:
        return []
    if asn.assignment_kind == "team":
        return [member.employee for member in asn.members if member.employee]
    if asn.employee:
        return [asn.employee]
    return []


def _report_location(asset: Asset | None, *people: Employee | None) -> str:
    """Where the employee is. An asset with no employee keeps its own location."""
    place = holder_place([person for person in people if person is not None])
    if place:
        return place
    return _location_cell(asset.location if asset is not None else None)


_SPEC_DETAIL_KEYS = (
    "processor",
    "generation",
    "ram",
    "ram_type",
    "storage",
    "storage_type",
    "gpu",
    "gpu_memory",
    "operating_system",
    "screen_size",
    "resolution",
    "panel_type",
    "ports",
    "connection_type",
    "storage_capacity",
    "interface",
    "cable_type",
    "length",
    "connector",
)


def _spec_report_fields(asset: Asset) -> dict[str, str]:
    spec = asset.specification
    return {
        "ram": _ram_cell(spec),
        "ssd": _ssd_cell(spec),
        "generation": _generation_cell(spec),
    }


def _spec_details(asset: Asset) -> dict[str, str]:
    """Type-specific values used when a report is filtered to one asset type."""
    spec = asset.specification
    if spec is None:
        return {}
    details: dict[str, str] = {}
    for key in _SPEC_DETAIL_KEYS:
        value = getattr(spec, key, None)
        text = "" if value is None else str(value).strip()
        if text:
            details[key] = text
    extra = spec.other_details if isinstance(spec.other_details, dict) else {}
    for key, value in extra.items():
        text = "" if value is None else str(value).strip()
        if text and key not in details:
            details[str(key)] = text
    return details


def _with_spec_details(row: dict, asset: Asset) -> dict:
    row["spec_details"] = _spec_details(asset)
    return row


def _report_health(asset: Asset, status: str) -> str:
    """Health is reported only while the type's Track lifecycle box is ticked."""
    asset_type = asset.asset_type
    if asset_type is None or not asset_type.track_lifecycle:
        return ""
    return LEVEL_LABELS.get(status, status)


# Text a spreadsheet would run as a formula when the file is opened (CSV injection).
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")
_PLAIN_NUMBER = re.compile(r"[+-]?\d+(\.\d+)?")


def _csv_safe(value: Any) -> str:
    """Prefix formula-like text with ' so Excel shows it instead of running it.

    Plain numbers such as -5.00 are left alone.
    """
    text = "" if value is None else str(value)
    if text.startswith(_FORMULA_START) and not _PLAIN_NUMBER.fullmatch(text):
        return "'" + text
    return text


def _csv_response(filename: str, headers: list[str], rows: list[list[Any]]) -> StreamingResponse:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([_csv_safe(v) for v in headers])
    writer.writerows([_csv_safe(v) for v in row] for row in rows)
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _is_date_header(header: str) -> bool:
    return "date" in header.lower()


def _is_number_header(header: str) -> bool:
    return any(k in header.lower() for k in ("cost", "count", "price", "amount", "value"))


def _col_content_lens(headers: list[str], rows: list[list[Any]]) -> list[int]:
    widths = [len(h) for h in headers]
    for row in rows:
        for i, value in enumerate(row):
            if i < len(widths):
                widths[i] = max(widths[i], len(str(value if value is not None else "")))
    return widths


def _xlsx_col_width(header: str, content_len: int) -> float:
    key = header.strip().upper()
    floor = 16 if key in {"RAM", "SSD", "GENERATION", "ASSET ID", "SERIAL NUMBER"} else 12
    return min(max(floor, content_len + 3), 48)


def _pdf_col_widths(headers: list[str], rows: list[list[Any]], available: float) -> list[float]:
    chars = _col_content_lens(headers, rows)
    raw: list[float] = []
    for header, length in zip(headers, chars):
        width = max(36, min(length * 4.8 + 12, 160))
        if header.strip().upper() in {"RAM", "SSD", "GENERATION"}:
            width = max(width, 62)
        raw.append(width)
    total = sum(raw) or 1
    scale = available / total
    if scale >= 1:
        return [w * scale for w in raw]
    return [max(30, w * scale) for w in raw]


def _pdf_cell_text(text: Any) -> str:
    raw = escape(_cells([text])[0]) or "&nbsp;"
    return raw.replace(" ", "&nbsp;")


def _typed_cell(value: str, is_date: bool, is_number: bool) -> Any:
    if value == "":
        return None
    if is_date:
        try:
            return date.fromisoformat(value)
        except ValueError:
            return value
    if is_number:
        try:
            return float(value) if "." in value else int(value)
        except ValueError:
            return value
    return value


def _xlsx_bytes(title: str, headers: list[str], rows: list[list[Any]]) -> bytes:
    wb = Workbook()
    ws = wb.active
    sheet_title = re.sub(r"\s+", " ", re.sub(r"[\[\]:*?/\\]", " ", title)).strip()
    ws.title = sheet_title[:31].strip() or "Report"
    ws.append(headers)

    date_cols = {i for i, h in enumerate(headers) if _is_date_header(h)}
    number_cols = {i for i, h in enumerate(headers) if _is_number_header(h)}

    for row in rows:
        ws.append(
            [
                _typed_cell(v, i in date_cols, i in number_cols)
                for i, v in enumerate(_cells(row))
            ]
        )
        # openpyxl stores text starting with "=" as a live formula. Report values are
        # data typed into the app, never formulas, so keep them as plain text.
        for cell in ws[ws.max_row]:
            if cell.data_type == "f":
                cell.data_type = "s"

    header_font = Font(bold=True, color=HEADER_TEXT, name="Calibri", size=11)
    header_fill = PatternFill(fill_type="solid", fgColor=HEADER_FILL)
    one_line = Alignment(horizontal="center", vertical="center", wrap_text=False)
    header_border = Border(
        left=Side(style="thin", color="B7D3E3"),
        right=Side(style="thin", color="B7D3E3"),
        top=Side(style="thin", color="B7D3E3"),
        bottom=Side(style="medium", color=HEADER_TEXT),
    )
    ws.row_dimensions[1].height = 22
    for cell in ws[1]:
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = one_line
        cell.border = header_border

    for row_cells in ws.iter_rows(min_row=2):
        ws.row_dimensions[row_cells[0].row].height = 18
        for cell in row_cells:
            cell.alignment = one_line

    for i in date_cols:
        for row_cells in ws.iter_rows(min_row=2, min_col=i + 1, max_col=i + 1):
            cell = row_cells[0]
            if isinstance(cell.value, date):
                cell.number_format = "yyyy-mm-dd"
    for i in number_cols:
        for row_cells in ws.iter_rows(min_row=2, min_col=i + 1, max_col=i + 1):
            cell = row_cells[0]
            if isinstance(cell.value, float):
                cell.number_format = "#,##0.00"
            elif isinstance(cell.value, int):
                cell.number_format = "#,##0"

    content_lens = _col_content_lens(headers, rows)
    for col_idx, header in enumerate(headers, start=1):
        ws.column_dimensions[get_column_letter(col_idx)].width = _xlsx_col_width(
            header, content_lens[col_idx - 1]
        )

    last_col = get_column_letter(max(len(headers), 1))
    last_row = max(ws.max_row, 1)
    ws.auto_filter.ref = f"A1:{last_col}{last_row}"
    ws.freeze_panes = "A2"
    ws.print_title_rows = "1:1"

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _xlsx_response(
    filename: str, title: str, headers: list[str], rows: list[list[Any]]
) -> StreamingResponse:
    return StreamingResponse(
        io.BytesIO(_xlsx_bytes(title, headers, rows)),
        media_type=XLSX_MEDIA,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _pdf_bytes(title: str, headers: list[str], rows: list[list[Any]]) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=14 * mm,
        bottomMargin=12 * mm,
        title=title,
    )
    styles = getSampleStyleSheet()
    heading = ParagraphStyle(
        "ReportTitle",
        parent=styles["Heading1"],
        fontSize=14,
        textColor=colors.HexColor("#1F3F54"),
        spaceAfter=0,
    )
    cell_style = ParagraphStyle(
        "ReportCell",
        fontName="Helvetica",
        fontSize=8,
        leading=10,
        alignment=1,
        textColor=colors.HexColor("#1F3F54"),
    )
    header_style = ParagraphStyle(
        "ReportHeader",
        parent=cell_style,
        fontName="Helvetica-Bold",
        textColor=colors.HexColor(f"#{HEADER_TEXT}"),
        backColor=colors.HexColor(f"#{HEADER_FILL}"),
        alignment=1,
        leading=11,
    )

    def cell(text: Any, style: ParagraphStyle) -> Paragraph:
        return Paragraph(_pdf_cell_text(text), style)

    data = [[cell(h, header_style) for h in headers]]
    for row in rows:
        data.append([cell(v, cell_style) for v in row])

    available = landscape(A4)[0] - 24 * mm
    col_widths = _pdf_col_widths(headers, rows, available)
    table = Table(data, colWidths=col_widths, repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(f"#{HEADER_FILL}")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor(f"#{HEADER_TEXT}")),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("BACKGROUND", (0, 1), (-1, -1), colors.white),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#EAF5FA")]),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#B7D3E3")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, 0), 7),
                ("BOTTOMPADDING", (0, 0), (-1, 0), 7),
                ("TOPPADDING", (0, 1), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 1), (-1, -1), 4),
            ]
        )
    )

    doc.build([Paragraph(escape(title), heading), Spacer(1, 8), table])
    return buf.getvalue()


def _pdf_response(
    filename: str, title: str, headers: list[str], rows: list[list[Any]]
) -> StreamingResponse:
    return StreamingResponse(
        io.BytesIO(_pdf_bytes(title, headers, rows)),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _export(
    fmt: str,
    stem: str,
    title: str,
    headers: list[str],
    rows: list[list[Any]],
) -> StreamingResponse | None:
    fmt = (fmt or "json").strip().lower()
    if fmt == "json":
        return None
    if fmt == "csv":
        return _csv_response(f"{stem}.csv", headers, rows)
    if fmt in {"xlsx", "excel"}:
        return _xlsx_response(f"{stem}.xlsx", title, headers, rows)
    if fmt == "pdf":
        return _pdf_response(f"{stem}.pdf", title, headers, rows)
    raise HTTPException(status_code=400, detail="Unsupported format. Use json, csv, xlsx, or pdf.")


@router.get("/complete-assets")
def complete_asset_report(
    format: str = Query("json"),
    period: str = Query("all"),
    view: ReportView = Depends(report_view),
    db: Session = Depends(get_db),
    _: User = Depends(require_read("reports")),
):
    period = _normalize_period(period)
    assets = (
        _filter_period(
            db.query(Asset).options(
                joinedload(Asset.asset_type),
                joinedload(Asset.vendor),
                joinedload(Asset.specification),
            ),
            _asset_event_date(),
            period,
        )
        .order_by(Asset.asset_code)
        .all()
    )
    health_map = build_health_map(db, assets)
    open_by_asset = _open_assignments(db, [asset.id for asset in assets])
    rows_data = []
    for a in assets:
        health = health_map[a.id]
        asn = open_by_asset.get(a.id)
        rows_data.append(
            _with_spec_details(
                {
                    "asset_code": a.asset_code,
                    "asset_type": format_asset_type_name(a.asset_type.name),
                    "brand": a.brand,
                    "model": a.model,
                    **_spec_report_fields(a),
                    "serial_number": a.serial_number or "Not recorded",
                    "vendor": a.vendor.name if a.vendor else "",
                    "purchase_date": _display_date(a.purchase_date),
                    "purchase_cost": str(a.purchase_cost) if a.purchase_cost is not None else "",
                    "current_value": str(health.current_value) if health.current_value is not None else "",
                    "status": a.status,
                    "health": _report_health(a, health.status),
                    "employee": holder_name(asn) or "",
                    "location": _report_location(a, *_assignment_people(asn)),
                },
                a,
            )
        )
    rows_data = _apply_view_filters(rows_data, view)
    include_health = any(r["health"] for r in rows_data)
    headers = [
        "Asset ID",
        "Asset Type",
        "Brand",
        "Model",
        "RAM",
        "SSD",
        "Generation",
        "Serial Number",
        "Vendor",
        "Purchase Date",
        "Purchase Cost",
        "Current Value",
        "Status",
        *(["Health"] if include_health else []),
        "Employee",
        "Location",
    ]
    table_rows = [
        [
            r["asset_code"],
            r["asset_type"],
            r["brand"],
            r["model"],
            r["ram"],
            r["ssd"],
            r["generation"],
            r["serial_number"],
            r["vendor"],
            r["purchase_date"],
            r["purchase_cost"],
            r["current_value"],
            r["status"],
            *([r["health"]] if include_health else []),
            r["employee"],
            r["location"],
        ]
        for r in rows_data
    ]
    exported = _export(
        format,
        _stem("complete_assets", period),
        _report_title("Complete Asset Report", period, "purchase or registration date", view.note),
        headers,
        table_rows,
    )
    if exported is not None:
        return exported
    return rows_data


@router.get("/employee-assets")
def employee_asset_report(
    format: str = Query("json"),
    period: str = Query("all"),
    view: ReportView = Depends(report_view),
    db: Session = Depends(get_db),
    _: User = Depends(require_read("reports")),
):
    period = _normalize_period(period)
    asns = (
        _filter_period(
            db.query(AssetAssignment)
            .options(
                joinedload(AssetAssignment.asset).joinedload(Asset.asset_type),
                joinedload(AssetAssignment.asset).joinedload(Asset.specification),
                joinedload(AssetAssignment.employee),
                joinedload(AssetAssignment.members).joinedload(AssignmentMember.employee),
            )
            .filter(AssetAssignment.returned_date.is_(None)),
            AssetAssignment.assigned_date,
            period,
        )
        .order_by(AssetAssignment.assigned_date)
        .all()
    )
    rows_data = []
    for a in asns:
        if a.assignment_kind == "team" and a.team_department:
            for member in a.members:
                emp = member.employee
                if not emp:
                    continue
                rows_data.append(
                    _with_spec_details(
                        {
                            "employee_code": emp.employee_code,
                            "employee_name": emp.name,
                            "department": emp.department,
                            "location": _report_location(a.asset, emp),
                            "asset_code": a.asset.asset_code,
                            "asset_type": format_asset_type_name(a.asset.asset_type.name),
                            **_spec_report_fields(a.asset),
                            "assigned_date": _display_date(a.assigned_date),
                            "assignment_type": team_label(a.team_department),
                        },
                        a.asset,
                    )
                )
        elif a.employee:
            rows_data.append(
                _with_spec_details(
                    {
                        "employee_code": a.employee.employee_code,
                        "employee_name": a.employee.name,
                        "department": a.employee.department,
                        "location": _report_location(a.asset, a.employee),
                        "asset_code": a.asset.asset_code,
                        "asset_type": format_asset_type_name(a.asset.asset_type.name),
                        **_spec_report_fields(a.asset),
                        "assigned_date": _display_date(a.assigned_date),
                        "assignment_type": "Individual",
                    },
                    a.asset,
                )
            )
    rows_data.sort(key=lambda r: (r["employee_name"], r["asset_code"]))
    rows_data = _apply_view_filters(rows_data, view)
    headers = [
        "Employee Code",
        "Employee Name",
        "Department",
        "Location",
        "Asset ID",
        "Asset Type",
        "RAM",
        "SSD",
        "Generation",
        "Assigned Date",
        "Assignment Type",
    ]
    table_rows = [
        [
            r["employee_code"],
            r["employee_name"],
            r["department"],
            r["location"],
            r["asset_code"],
            r["asset_type"],
            r["ram"],
            r["ssd"],
            r["generation"],
            r["assigned_date"],
            r["assignment_type"],
        ]
        for r in rows_data
    ]
    exported = _export(
        format,
        _stem("employee_assets", period),
        _report_title("Employee Asset Report", period, "assignment date, still open", view.note),
        headers,
        table_rows,
    )
    if exported is not None:
        return exported
    return rows_data


@router.get("/team-assets")
def team_asset_report(
    format: str = Query("json"),
    period: str = Query("all"),
    view: ReportView = Depends(report_view),
    db: Session = Depends(get_db),
    _: User = Depends(require_read("reports")),
):
    period = _normalize_period(period)
    asns = (
        _filter_period(
            db.query(AssetAssignment)
            .options(
                joinedload(AssetAssignment.asset).joinedload(Asset.asset_type),
                joinedload(AssetAssignment.asset).joinedload(Asset.specification),
                joinedload(AssetAssignment.members).joinedload(AssignmentMember.employee),
            )
            .filter(
                AssetAssignment.returned_date.is_(None),
                AssetAssignment.assignment_kind == "team",
            ),
            AssetAssignment.assigned_date,
            period,
        )
        .order_by(AssetAssignment.assigned_date)
        .all()
    )
    rows_data = []
    for a in asns:
        if not a.team_department:
            continue
        members = sorted(m.employee.name for m in a.members if m.employee)
        rows_data.append(
            _with_spec_details(
                {
                    "team": a.team_department,
                    "asset_code": a.asset.asset_code,
                    "asset_type": format_asset_type_name(a.asset.asset_type.name),
                    **_spec_report_fields(a.asset),
                    "members": ", ".join(members),
                    "location": _report_location(
                        a.asset, *[member.employee for member in a.members if member.employee]
                    ),
                    "member_count": len(members),
                    "assigned_date": _display_date(a.assigned_date),
                },
                a.asset,
            )
        )
    rows_data.sort(key=lambda r: (r["team"], r["asset_code"]))
    rows_data = _apply_view_filters(rows_data, view)
    headers = [
        "Team",
        "Asset ID",
        "Asset Type",
        "RAM",
        "SSD",
        "Generation",
        "Members",
        "Location",
        "Member Count",
        "Assigned Date",
    ]
    table_rows = [
        [
            r["team"],
            r["asset_code"],
            r["asset_type"],
            r["ram"],
            r["ssd"],
            r["generation"],
            r["members"],
            r["location"],
            r["member_count"],
            r["assigned_date"],
        ]
        for r in rows_data
    ]
    exported = _export(
        format,
        _stem("team_assets", period),
        _report_title("Team Asset Report", period, "assignment date, still open", view.note),
        headers,
        table_rows,
    )
    if exported is not None:
        return exported
    return rows_data


@router.get("/vendor-assets")
def vendor_asset_report(
    format: str = Query("json"),
    period: str = Query("all"),
    view: ReportView = Depends(report_view),
    db: Session = Depends(get_db),
    _: User = Depends(require_read("reports")),
):
    period = _normalize_period(period)
    assets = (
        _filter_period(
            db.query(Asset)
            .options(
                joinedload(Asset.asset_type),
                joinedload(Asset.vendor),
                joinedload(Asset.specification),
            )
            .filter(Asset.vendor_id.isnot(None))
            .join(Vendor),
            _asset_event_date(),
            period,
        )
        .order_by(Vendor.name)
        .all()
    )
    rows_data = [
        _with_spec_details(
            {
                "vendor": a.vendor.name if a.vendor else "",
                "asset_code": a.asset_code,
                "asset_type": format_asset_type_name(a.asset_type.name),
                "location": _report_location(a),
                "purchase_date": _display_date(a.purchase_date),
                "purchase_cost": str(a.purchase_cost) if a.purchase_cost is not None else "",
            },
            a,
        )
        for a in assets
    ]
    rows_data = _apply_view_filters(rows_data, view)
    headers = ["Vendor", "Asset ID", "Asset Type", "Location", "Purchase Date", "Purchase Cost"]
    table_rows = [
        [
            r["vendor"],
            r["asset_code"],
            r["asset_type"],
            r["location"],
            r["purchase_date"],
            r["purchase_cost"],
        ]
        for r in rows_data
    ]
    exported = _export(
        format,
        _stem("vendor_assets", period),
        _report_title("Vendor Asset Report", period, "purchase or registration date", view.note),
        headers,
        table_rows,
    )
    if exported is not None:
        return exported
    return rows_data


@router.get("/repairs")
def repair_report(
    format: str = Query("json"),
    period: str = Query("all"),
    view: ReportView = Depends(report_view),
    db: Session = Depends(get_db),
    _: User = Depends(require_read("reports")),
):
    period = _normalize_period(period)
    repairs = (
        _filter_period(
            db.query(AssetRepair).options(joinedload(AssetRepair.asset)),
            AssetRepair.repair_date,
            period,
        )
        .order_by(AssetRepair.repair_date.desc())
        .all()
    )
    open_by_asset = _open_assignments(db, [repair.asset_id for repair in repairs])
    rows_data = []
    for r in repairs:
        asn = open_by_asset.get(r.asset_id)
        rows_data.append(
            {
                "asset_code": r.asset.asset_code,
                "location": _report_location(r.asset, *_assignment_people(asn)),
                "employee": holder_name(asn) or "",
                "problem": r.problem,
                "repair_date": _display_date(r.repair_date),
                "repair_cost": str(r.repair_cost) if r.repair_cost is not None else "",
                "status": r.status,
            }
        )
    rows_data = _apply_view_filters(rows_data, view)
    headers = ["Asset", "Location", "Employee", "Problem", "Repair Date", "Repair Cost", "Status"]
    table_rows = [
        [
            r["asset_code"],
            r["location"],
            r["employee"],
            r["problem"],
            r["repair_date"],
            r["repair_cost"],
            r["status"],
        ]
        for r in rows_data
    ]
    exported = _export(
        format,
        _stem("repairs", period),
        _report_title("Repair Report", period, "repair date", view.note),
        headers,
        table_rows,
    )
    if exported is not None:
        return exported
    return rows_data


@router.get("/dumped")
def dumped_report(
    format: str = Query("json"),
    period: str = Query("all"),
    view: ReportView = Depends(report_view),
    db: Session = Depends(get_db),
    _: User = Depends(require_read("reports")),
):
    period = _normalize_period(period)
    assets = (
        _filter_period(
            db.query(Asset)
            .options(joinedload(Asset.asset_type), joinedload(Asset.specification))
            .filter(Asset.status == "DUMPED"),
            Asset.dumped_at,
            period,
        )
        .order_by(Asset.asset_code)
        .all()
    )
    rows_data = []
    for a in assets:
        rows_data.append(
            _with_spec_details(
                {
                    "asset_code": a.asset_code,
                    "asset_type": format_asset_type_name(a.asset_type.name),
                    "location": _report_location(a),
                    **_spec_report_fields(a),
                    "purchase_date": _display_date(a.purchase_date),
                    "purchase_cost": str(a.purchase_cost) if a.purchase_cost is not None else "",
                    "dump_date": _display_date(a.dumped_at),
                    "dump_reason": a.dump_reason or "",
                },
                a,
            )
        )
    rows_data = _apply_view_filters(rows_data, view)
    headers = [
        "Asset",
        "Type",
        "Location",
        "RAM",
        "SSD",
        "Generation",
        "Purchase Date",
        "Purchase Cost",
        "Dump Date",
        "Dump Reason",
    ]
    table_rows = [
        [
            r["asset_code"],
            r["asset_type"],
            r["location"],
            r["ram"],
            r["ssd"],
            r["generation"],
            r["purchase_date"],
            r["purchase_cost"],
            r["dump_date"],
            r["dump_reason"],
        ]
        for r in rows_data
    ]
    exported = _export(
        format,
        _stem("dumped_assets", period),
        _report_title("Dumped Asset Report", period, "dump date", view.note),
        headers,
        table_rows,
    )
    if exported is not None:
        return exported
    return rows_data
