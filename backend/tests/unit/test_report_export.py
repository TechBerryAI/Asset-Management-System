"""Unit tests for report download heading visibility and spec columns."""

from io import BytesIO
from types import SimpleNamespace

import pytest
from openpyxl import load_workbook

from app.routers.reports import (
    HEADER_TEXT,
    ReportView,
    _apply_view_filters,
    _generation_cell,
    _pdf_bytes,
    _pdf_col_widths,
    _ram_cell,
    _report_health,
    _spec_details,
    _ssd_cell,
    _xlsx_bytes,
    _xlsx_col_width,
)

HEADERS = ["Asset ID", "Asset Type", "Brand"]
ROWS = [["AST-00001", "Laptop", "Dell"]]


@pytest.mark.unit
def test_xlsx_column_headings_are_visible():
    wb = load_workbook(BytesIO(_xlsx_bytes("Complete Asset Report", HEADERS, ROWS)))
    ws = wb.active
    heading_row = [cell.value for cell in ws[1]]
    assert heading_row == HEADERS
    assert ws.row_dimensions[1].height == 22
    for cell in ws[1]:
        rgb = (cell.font.color.rgb or "").upper()
        assert rgb.endswith(HEADER_TEXT)
        assert cell.font.bold is True
        assert cell.fill.fgColor.rgb.upper().endswith("7BAAC9")


@pytest.mark.unit
def test_pdf_export_builds_file():
    pdf = _pdf_bytes("Complete Asset Report", HEADERS, ROWS)
    assert pdf.startswith(b"%PDF")
    assert len(pdf) > 500


@pytest.mark.unit
def test_spec_columns_use_saved_values():
    spec = SimpleNamespace(
        ram="16 GB",
        ram_type="DDR5",
        storage="512 GB",
        storage_type="NVMe SSD",
        storage_capacity=None,
        generation="13th Gen",
    )
    assert _ram_cell(spec) == "16 GB DDR5"
    assert _ssd_cell(spec) == "512 GB NVMe SSD"
    assert _generation_cell(spec) == "13th Gen"


@pytest.mark.unit
def test_spec_columns_are_empty_without_specs():
    assert _ram_cell(None) == ""
    assert _ssd_cell(None) == ""
    assert _generation_cell(None) == ""


@pytest.mark.unit
def test_ssd_column_uses_storage_capacity_for_drive_assets():
    spec = SimpleNamespace(
        ram=None,
        ram_type=None,
        storage=None,
        storage_type="SSD",
        storage_capacity="1 TB",
        generation=None,
    )
    assert _ssd_cell(spec) == "1 TB SSD"
    assert _ram_cell(spec) == ""
    assert _generation_cell(spec) == ""


@pytest.mark.unit
def test_ram_column_uses_capacity_for_memory_modules():
    spec = SimpleNamespace(
        ram=None,
        ram_type="DDR4",
        storage=None,
        storage_type=None,
        storage_capacity="16 GB",
        generation=None,
    )
    assert _ram_cell(spec) == "16 GB DDR4"
    assert _ssd_cell(spec) == ""


@pytest.mark.unit
def test_xlsx_keeps_spec_values_on_one_line():
    headers = ["Asset ID", "RAM", "SSD", "Generation"]
    rows = [["AST-CPU-00001", "16 GB DDR4", "512 GB SSD", "8th Gen"]]
    wb = load_workbook(BytesIO(_xlsx_bytes("Complete Asset Report", headers, rows)))
    ws = wb.active
    assert ws["B2"].value == "16 GB DDR4"
    assert ws["B2"].alignment.wrap_text is not True
    assert ws["B1"].alignment.wrap_text is not True
    assert ws.column_dimensions["B"].width >= 16
    assert ws.column_dimensions["C"].width >= 16
    assert _xlsx_col_width("RAM", len("16 GB DDR4")) >= 16


@pytest.mark.unit
def test_pdf_gives_spec_columns_room_for_one_line():
    headers = ["Asset ID", "RAM", "SSD", "Generation"]
    rows = [["AST-CPU-00001", "16 GB DDR4", "512 GB SSD", "8th Gen"]]
    widths = _pdf_col_widths(headers, rows, 700)
    ram_width = widths[headers.index("RAM")]
    ssd_width = widths[headers.index("SSD")]
    assert ram_width >= 62
    assert ssd_width >= 62
    assert abs(sum(widths) - 700) < 1


@pytest.mark.unit
def test_spec_details_keeps_type_specific_fields():
    spec = SimpleNamespace(
        connection_type="USB",
        other_details={"connection_type": "Wi-Fi", "print_type": "Laser", "color_mode": " Color "},
    )
    details = _spec_details(SimpleNamespace(specification=spec))
    assert details["connection_type"] == "USB"
    assert details["print_type"] == "Laser"
    assert details["color_mode"] == "Color"
    assert "ram" not in details
    assert _spec_details(SimpleNamespace(specification=None)) == {}


@pytest.mark.unit
def test_report_health_follows_track_lifecycle():
    tracked = SimpleNamespace(asset_type=SimpleNamespace(track_lifecycle=True))
    untracked = SimpleNamespace(asset_type=SimpleNamespace(track_lifecycle=False))
    assert _report_health(tracked, "HEALTHY") == "Healthy"
    assert _report_health(untracked, "HEALTHY") == ""
    assert _report_health(SimpleNamespace(asset_type=None), "CRITICAL") == ""


@pytest.mark.unit
def test_xlsx_never_turns_typed_text_into_a_formula():
    data = _xlsx_bytes(
        "Assets",
        ["Brand", "Purchase cost"],
        [['=HYPERLINK("http://evil.example","Click")', "1500.00"]],
    )
    row = list(load_workbook(BytesIO(data)).active.iter_rows(min_row=2, max_row=2))[0]
    assert row[0].value == '=HYPERLINK("http://evil.example","Click")'
    assert row[0].data_type == "s"
    assert row[1].value == 1500


@pytest.mark.unit
def test_view_filters_keep_only_the_chosen_type_status_and_search():
    rows = [
        {
            "asset_code": "AST-LAP-00001",
            "asset_type": "Laptop",
            "brand": "Dell",
            "status": "AVAILABLE",
            "spec_details": {"processor": "Intel Core i5"},
        },
        {
            "asset_code": "AST-LAP-00002",
            "asset_type": "Laptop",
            "brand": "HP",
            "status": "UNDER_REPAIR",
            "spec_details": {"processor": "Intel Core i3"},
        },
        {
            "asset_code": "AST-MON-00001",
            "asset_type": "Monitor",
            "brand": "Dell",
            "status": "AVAILABLE",
            "spec_details": {},
        },
    ]
    chosen = _apply_view_filters(
        rows,
        ReportView(asset_type="laptop", status="AVAILABLE", q="core i5"),
    )
    assert [row["asset_code"] for row in chosen] == ["AST-LAP-00001"]
    assert _apply_view_filters(rows, ReportView()) == rows
    assert _apply_view_filters(rows, ReportView(q="under repair"))[0]["asset_code"] == "AST-LAP-00002"


@pytest.mark.unit
def test_xlsx_sheet_name_drops_characters_excel_rejects():
    data = _xlsx_bytes('Complete Asset Report — Laptop: "i5" / AVAILABLE', ["Asset ID"], [["AST-1"]])
    assert load_workbook(BytesIO(data)).active.title == "Complete Asset Report — Laptop"


@pytest.mark.unit
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("=1+1", "'=1+1"),
        ("+cmd", "'+cmd"),
        ("-2+3", "'-2+3"),
        ("@SUM(A1)", "'@SUM(A1)"),
        ("\tcmd", "'\tcmd"),
        ("-5.00", "-5.00"),
        ("1500.00", "1500.00"),
        ("Dell", "Dell"),
        (None, ""),
    ],
)
def test_csv_cells_cannot_start_a_formula(value, expected):
    from app.routers.reports import _csv_safe

    assert _csv_safe(value) == expected
