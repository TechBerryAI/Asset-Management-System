"""Invoice PDF import against the synthetic corpus (plan item 6).

Every PDF in tests/fixtures/invoices is made up (see its README). Each one is uploaded through the real API, so a
value has to travel PDF -> text/OCR -> field detection -> database column -> API field, and the tests compare the
field it arrives in with what was printed. A change that swaps invoice number and PO number, taxable value and
tax, CGST and SGST, tax total and grand total, or vendor and customer fails here.
"""

from __future__ import annotations

import io
import json
import tempfile
from datetime import date as real_date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.asset import Asset, AssetType
from app.models.files import StoredFile
from app.models.invoice import InvoiceImport
from app.models.vendor import Vendor
from app.seed import ASSET_TYPES, _new_asset_type
from app.services import invoice_extraction, invoice_import
from tests.fixtures.users import _login_headers

CORPUS = Path(__file__).resolve().parents[1] / "fixtures" / "invoices"
MANIFEST: dict[str, dict] = json.loads((CORPUS / "manifest.json").read_text(encoding="utf-8"))["invoices"]

A, B, C, D = "inv_a_text_standard.pdf", "inv_b_text_sidepanel.pdf", "inv_c_gst_cgst_sgst.pdf", "inv_d_gst_igst.pdf"
E, F = "inv_e_scan_clean.pdf", "inv_f_scan_degraded.pdf"
G, H, NOT_AN_INVOICE, J = "inv_g_total_mismatch.pdf", "inv_h_no_invoice_number.pdf", "inv_i_not_an_invoice.pdf", "inv_j_usd_no_tax.pdf"
READABLE_TEXT = [A, B, C, D, G, H, J]

# manifest key -> field of the import as the API returns it (and as the review form shows it)
FIELD_OF = {
    "vendor_name": "vendor_name",
    "vendor_gstin": "vendor_gstin",
    "invoice_no": "invoice_no",
    "invoice_date": "invoice_date",
    "due_date": "due_date",
    "po_number": "po_number",
    "currency": "currency",
    "taxable": "subtotal",
    "cgst": "cgst",
    "sgst": "sgst",
    "igst": "igst",
    "tax_total": "tax_total",
    "grand_total": "grand_total",
}


def pdf(name: str) -> bytes:
    return (CORPUS / name).read_bytes()


@pytest.fixture(autouse=True)
def _today_is_after_the_corpus(monkeypatch):
    """The invoices are dated November 2026. Fix 'today' so the 'date in the future' rule does not depend on the clock."""

    class _Meta(type):
        def __instancecheck__(cls, obj):
            return isinstance(obj, real_date)

    class FixedDate(real_date, metaclass=_Meta):
        @classmethod
        def today(cls):
            return real_date(2026, 12, 3)

    monkeypatch.setattr(invoice_import, "date", FixedDate)


@pytest.fixture
def types(db: Session) -> dict[str, AssetType]:
    """The asset types the application seeds, i.e. the company's master list. A list made up here would hide the
    mismatch between the reader's words and the real codes (its keyboard type is KEYBD, not KEYBOARD)."""
    rows = {code: _new_asset_type(code, name) for code, name in ASSET_TYPES}
    db.add_all(rows.values())
    db.commit()
    return rows


@pytest.fixture
def vendors(db: Session) -> dict[str, Vendor]:
    """The vendors of the corpus, so the import can match them by GSTIN."""
    made: dict[str, Vendor] = {}
    for n, (gstin, name) in enumerate(sorted({(m["vendor_gstin"], m["vendor_name"]) for m in MANIFEST.values() if m.get("vendor_gstin")}), 1):
        made[gstin] = Vendor(vendor_code=f"SYN-{n:03d}", name=name, gst_number=gstin, status="Active")
    db.add_all(made.values())
    db.commit()
    return made


def upload(client: TestClient, headers: dict, name: str | None = None, *, data: bytes | None = None, filename: str | None = None):
    content = data if data is not None else pdf(name)  # type: ignore[arg-type]
    return client.post(
        "/api/invoice-imports", headers=headers, files={"file": (filename or name or "invoice.pdf", io.BytesIO(content), "application/pdf")}
    )


def printed(body: dict, name: str) -> dict:
    """{manifest key: (what the invoice printed, what the import holds)}"""
    truth = MANIFEST[name]
    return {key: (truth[key], body[field]) for key, field in FIELD_OF.items() if key in truth}


# ------------------------------------------------------------------ digital invoices


@pytest.mark.integration
@pytest.mark.parametrize("name", READABLE_TEXT)
def test_every_printed_value_arrives_in_its_own_field(client: TestClient, auth_headers: dict, vendors, name: str):
    response = upload(client, auth_headers, name)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["extraction_method"] == "text"
    for key, (wanted, got) in printed(body, name).items():
        assert got == wanted, f"{name}: {key} should be {wanted!r}, the import holds {got!r}"
    header = body["extracted"]["header"]
    assert header.get("customer_name") == MANIFEST[name]["customer_name"]
    assert header.get("customer_gstin") == MANIFEST[name]["customer_gstin"]


@pytest.mark.integration
@pytest.mark.parametrize("name", READABLE_TEXT)
def test_no_value_is_read_into_the_neighbouring_field(client: TestClient, auth_headers: dict, vendors, name: str):
    body = upload(client, auth_headers, name).json()
    if body["invoice_no"] and body["po_number"]:
        assert body["invoice_no"] != body["po_number"]
    amounts = [body[k] for k in ("subtotal", "tax_total", "grand_total") if body[k] is not None]
    assert len(amounts) == len(set(amounts)) or name == J  # J has no tax; its taxable value and total are the same figure
    if body["cgst"] and body["sgst"]:
        assert body["igst"] is None  # a sale carries CGST + SGST or IGST, not both
    if body["igst"]:
        assert body["cgst"] is None and body["sgst"] is None
    assert body["vendor_name"] != body["extracted"]["header"].get("customer_name")
    if body["vendor_gstin"]:
        assert body["vendor_gstin"] != body["extracted"]["header"].get("customer_gstin")


@pytest.mark.integration
def test_the_worked_example_invoice_number_and_grand_total(client: TestClient, auth_headers: dict, vendors):
    body = upload(client, auth_headers, A).json()
    assert body["invoice_no"] == "INV-2026-0042"  # not the PO, the reference, the vendor or an asset number
    assert body["po_number"] == "PO-2026-1187"
    assert body["grand_total"] == "118000.00"  # not the taxable value (100000.00) or the tax (18000.00)
    assert (body["subtotal"], body["tax_total"]) == ("100000.00", "18000.00")


@pytest.mark.integration
@pytest.mark.parametrize("name", READABLE_TEXT)
def test_item_lines_carry_quantity_rate_amount_hsn_and_discount(client: TestClient, auth_headers: dict, vendors, types, name: str):
    body = upload(client, auth_headers, name).json()
    lines = body["extracted"]["lines"]
    wanted = MANIFEST[name]["lines"]
    assert len(lines) == len(wanted), [ln["description"] for ln in lines]
    for got, truth in zip(lines, wanted):
        assert got["description"].startswith(truth["description_starts"][:20]), got["description"]
        assert got["quantity"] == truth["quantity"]
        assert got["unit_price"] == truth["unit_price"]
        assert got["amount"] == truth["amount"]
        assert got.get("discount_pct") == truth["discount_pct"]
        if truth["hsn"]:
            assert got.get("hsn") == truth["hsn"]


@pytest.mark.integration
@pytest.mark.parametrize("name", [A, B, C, D, G, H])
def test_one_row_per_unit_with_the_serial_numbers_the_invoice_prints(client: TestClient, auth_headers: dict, vendors, types, name: str):
    body = upload(client, auth_headers, name).json()
    truth = MANIFEST[name]
    assert len(body["items"]) == truth["units"]
    assert [i["serial_number"] for i in body["items"] if i["serial_number"]] == truth["serials"]


@pytest.mark.integration
def test_the_vendor_is_matched_by_gstin_and_the_buyer_is_never_the_vendor(client: TestClient, auth_headers: dict, vendors):
    body = upload(client, auth_headers, A).json()
    assert body["vendor_id"] == vendors["27TESTK1001A1Z1"].id
    assert body["vendor_name"] == "Kestrelon Demo Traders Pvt Ltd"
    # matched on a GSTIN that was read clearly: not a guess, so no "Check" on the vendor
    assert body["confidence"]["vendor_id"] == "high"
    assert not [i for i in body["issues"] if "vendor" in " ".join(i["fields"])], body["issues"]
    assert body["extracted"]["header"]["customer_name"] == "Orchid Test Industries Pvt Ltd"


@pytest.mark.integration
def test_the_layout_does_not_matter_vendor_top_right_side_panel_and_table_in_the_middle(client: TestClient, auth_headers: dict, vendors, types):
    body = upload(client, auth_headers, B).json()
    assert (body["invoice_no"], body["po_number"], body["vendor_name"]) == ("VTS-26-00317", "4500012345", "Valdora Test Systems LLP")
    assert (body["subtotal"], body["tax_total"], body["grand_total"]) == ("160650.00", "28917.00", "189567.00")
    assert body["extracted"]["header"]["customer_name"] == "Jacaranda Demo Labs Pvt Ltd"
    assert [(ln["quantity"], ln["unit_price"]) for ln in body["extracted"]["lines"]] == [(3, "55000.00"), (6, "650.00")]


@pytest.mark.integration
def test_cgst_sgst_and_igst_invoices(client: TestClient, auth_headers: dict, vendors, types):
    gst = upload(client, auth_headers, C).json()
    assert (gst["cgst"], gst["sgst"], gst["igst"]) == ("7092.00", "7092.00", None)
    assert (gst["subtotal"], gst["tax_total"], gst["grand_total"]) == ("78800.00", "14184.00", "92984.00")
    assert gst["extracted"]["header"]["cgst_rate"] == "9" and gst["extracted"]["header"]["sgst_rate"] == "9"
    inter = upload(client, auth_headers, D).json()
    assert (inter["cgst"], inter["sgst"], inter["igst"]) == (None, None, "3680.96")
    assert (inter["subtotal"], inter["tax_total"], inter["grand_total"]) == ("20449.75", "3680.96", "24131.00")
    assert inter["extracted"]["header"]["igst_rate"] == "18"
    assert not [i for i in inter["issues"] if i["field"] in ("grand_total", "tax_total", "igst", "subtotal")], inter["issues"]


@pytest.mark.integration
def test_us_dollars_without_tax(client: TestClient, auth_headers: dict, vendors):
    body = upload(client, auth_headers, J).json()
    assert body["currency"] == "USD"
    assert (body["cgst"], body["sgst"], body["igst"], body["tax_total"]) == (None, None, None, None)
    assert body["grand_total"] == "2050.00"
    assert not [i for i in body["issues"] if i["field"] in ("grand_total", "currency", "subtotal")], body["issues"]


# ------------------------------------------------------------------ validation


@pytest.mark.integration
def test_consistent_invoices_raise_no_arithmetic_warnings(client: TestClient, auth_headers: dict, vendors, types):
    for name in (A, B, D, J):
        body = upload(client, auth_headers, name).json()
        math = [i for i in body["issues"] if i["field"] in ("grand_total", "tax_total", "cgst", "sgst", "igst", "subtotal", "items")]
        assert math == [], (name, math)


@pytest.mark.integration
def test_a_service_line_that_is_not_an_asset_is_pointed_out_but_the_totals_still_agree(client: TestClient, auth_headers: dict, vendors, types):
    # C also bills an installation service (2,000.00): the units found add up to 76,800.00 of the 78,800.00 taxable value.
    body = upload(client, auth_headers, C).json()
    math = [i for i in body["issues"] if i["field"] in ("grand_total", "tax_total", "cgst", "sgst", "igst", "subtotal", "items")]
    assert [i["field"] for i in math] == ["items"], math
    assert "2,000.00 less" in math[0]["message"] and math[0]["level"] == "warning"
    # a warning asks for a check; it does not stop the registration
    assert body["can_approve"] is True and not [i for i in body["issues"] if i["field"] in ("grand_total", "subtotal")]


@pytest.mark.integration
def test_an_invoice_whose_numbers_disagree_is_flagged_and_never_silently_corrected(client: TestClient, auth_headers: dict, vendors, types):
    body = upload(client, auth_headers, G).json()
    # as printed
    assert (body["subtotal"], body["cgst"], body["sgst"], body["tax_total"], body["grand_total"]) == (
        "50000.00", "4800.00", "4500.00", "9000.00", "59500.00",
    )
    warnings = [i for i in body["issues"] if i["level"] == "warning"]
    named = {f for i in warnings for f in i["fields"]}
    assert {"grand_total", "subtotal", "tax_total", "cgst", "sgst"} <= named
    assert any(i["field"] == "grand_total" and "59,000.00" in i["message"] and "59,500.00" in i["message"] for i in warnings)
    assert any(set(i["fields"]) == {"cgst", "sgst"} for i in warnings)
    assert any(set(i["fields"]) == {"tax_total", "cgst", "sgst"} for i in warnings)


@pytest.mark.integration
def test_a_missing_invoice_number_blocks_approval_and_is_not_guessed(client: TestClient, auth_headers: dict, vendors, types):
    body = upload(client, auth_headers, H).json()
    assert body["invoice_no"] is None
    assert body["po_number"] == "PO-2026-1210"  # the PO is not promoted to invoice number
    assert any(i["level"] == "error" and i["field"] == "invoice_no" and "missing" in i["message"] for i in body["issues"])
    assert body["can_approve"] is False
    assert client.post(f"/api/invoice-imports/{body['id']}/approve", headers=auth_headers).status_code == 400


@pytest.mark.integration
def test_a_document_that_is_not_an_invoice_is_sent_to_manual_entry(client: TestClient, auth_headers: dict, vendors):
    body = upload(client, auth_headers, NOT_AN_INVOICE).json()
    assert body["status"] == "NEEDS_MANUAL"
    assert "does not look like an invoice" in body["error"]
    assert (body["invoice_no"], body["vendor_name"], body["grand_total"], body["invoice_date"]) == (None, None, None, None)
    assert body["items"] == [] and body["can_approve"] is False


# ------------------------------------------------------------------ scans (the real OCR)


@pytest.mark.integration
def test_a_clean_scan_goes_through_ocr_and_every_field_is_right(client: TestClient, auth_headers: dict, vendors, types):
    body = upload(client, auth_headers, E).json()
    assert body["extraction_method"] == "ocr"
    for key, (wanted, got) in printed(body, E).items():
        assert got == wanted, f"{key}: printed {wanted!r}, the import holds {got!r}"
    assert body["extracted"]["header"]["customer_name"] == MANIFEST[E]["customer_name"]
    ocr = body["extracted"]["ocr"]
    assert ocr["mean"] >= 0.9 and ocr["scores"]["invoice_no"] >= 0.9
    assert body["confidence"]["invoice_no"] == "high" and body["confidence"]["grand_total"] == "high"
    assert not [i for i in body["issues"] if "poor quality" in i["message"]]
    assert [(ln["quantity"], ln["unit_price"], ln["amount"]) for ln in body["extracted"]["lines"]] == [
        (ln["quantity"], ln["unit_price"], ln["amount"]) for ln in MANIFEST[E]["lines"]
    ]


@pytest.mark.integration
def test_a_degraded_scan_never_gives_a_wrong_value_without_a_flag(client: TestClient, auth_headers: dict, vendors, types):
    body = upload(client, auth_headers, F).json()
    assert body["extraction_method"] == "ocr"
    wrong, right = [], []
    for key, (wanted, got) in printed(body, F).items():
        if got is None:
            continue  # nothing was read: the form shows it empty and the reviewer fills it in
        (right if got == wanted else wrong).append(key)
        if got != wanted:
            # a value the reader got wrong must be marked uncertain, never shown as read with confidence
            assert body["confidence"].get(FIELD_OF[key]) == "low", (key, wanted, got)
    assert wrong, "the corpus scan is meant to be misread somewhere (the total is 78,765.00 and is read as 76,765.00)"
    assert body["grand_total"] != MANIFEST[F]["grand_total"]
    assert set((body["confidence"] or {}).values()) == {"low"}  # a poor scan: nothing is trusted
    assert body["extracted"]["ocr"]["mean"] < invoice_extraction.OCR_POOR_SCAN
    assert any("poor quality" in i["message"] for i in body["issues"])
    # the swapped digit is caught by the invoice's own arithmetic even though the taxable value was not read
    assert any(i["field"] == "grand_total" and i["level"] == "warning" and "78,765.00" in i["message"] for i in body["issues"])
    # the invoice number was not found: that blocks approval, it is not invented
    assert body["invoice_no"] is None and body["can_approve"] is False
    assert any(i["field"] == "invoice_no" and i["level"] == "error" for i in body["issues"])


# ------------------------------------------------------------------ review, save, reload


@pytest.mark.integration
def test_a_corrected_value_is_saved_survives_reload_and_stops_being_a_guess(client: TestClient, auth_headers: dict, vendors, types):
    body = upload(client, auth_headers, F).json()
    original = body["extracted"]["header"]["grand_total"]
    corrected = client.put(
        f"/api/invoice-imports/{body['id']}",
        headers=auth_headers,
        json={"invoice_no": "OSE/26-27/1244", "invoice_date": "2026-11-09", "due_date": "2026-11-24", "po_number": "PO-77/2026",
              "currency": "inr", "subtotal": "66750.00", "igst": "12015.00", "tax_total": "12015.00", "grand_total": "78765.00"},
    )
    assert corrected.status_code == 200, corrected.text
    reloaded = client.get(f"/api/invoice-imports/{body['id']}", headers=auth_headers).json()
    assert (reloaded["invoice_no"], reloaded["po_number"], reloaded["invoice_date"], reloaded["due_date"]) == (
        "OSE/26-27/1244", "PO-77/2026", "2026-11-09", "2026-11-24",
    )
    assert (reloaded["subtotal"], reloaded["igst"], reloaded["cgst"], reloaded["sgst"], reloaded["tax_total"], reloaded["grand_total"]) == (
        "66750.00", "12015.00", None, None, "12015.00", "78765.00",
    )
    assert reloaded["currency"] == "INR"
    assert reloaded["confidence"]["grand_total"] == reloaded["confidence"]["invoice_no"] == "entered"
    assert reloaded["extracted"]["header"]["grand_total"] == original  # the original reading is kept beside the correction
    assert not [i for i in reloaded["issues"] if i["field"] == "grand_total"], reloaded["issues"]  # the arithmetic now agrees
    assert not [i for i in reloaded["issues"] if i["field"] == "invoice_no"]


@pytest.mark.integration
def test_a_correction_that_still_does_not_add_up_is_flagged_again(client: TestClient, auth_headers: dict, vendors, types):
    body = upload(client, auth_headers, C).json()
    changed = client.put(f"/api/invoice-imports/{body['id']}", headers=auth_headers, json={"grand_total": "99999.00"}).json()
    assert changed["grand_total"] == "99999.00"
    assert any(i["field"] == "grand_total" and "92,984.00" in i["message"] for i in changed["issues"])


@pytest.mark.integration
@pytest.mark.parametrize(
    "payload",
    [
        {"invoice_date": "2026-13-45"},
        {"due_date": "not a date"},
        {"grand_total": "abc"},
        {"grand_total": "-5"},
        {"cgst": "1.234"},
        {"sgst": "99999999999999999"},
        {"currency": "RUPEES"},
        {"currency": "1NR"},
        {"invoice_no": "x" * 61},
    ],
)
def test_invalid_corrections_are_refused_clearly(client: TestClient, auth_headers: dict, vendors, types, payload):
    body = upload(client, auth_headers, C).json()
    response = client.put(f"/api/invoice-imports/{body['id']}", headers=auth_headers, json=payload)
    assert response.status_code == 422, response.text
    assert "Traceback" not in response.text
    assert client.get(f"/api/invoice-imports/{body['id']}", headers=auth_headers).json()["grand_total"] == "92984.00"


# ------------------------------------------------------------------ registering assets


@pytest.mark.integration
def test_registering_assets_keeps_the_invoice_and_asset_link(client: TestClient, auth_headers: dict, vendors, types, db: Session):
    body = upload(client, auth_headers, A).json()
    assert body["can_approve"] is False  # four units have no serial number on the invoice
    items = body["items"]
    for n, item in enumerate(items):
        item["serial_number"] = item["serial_number"] or f"SYN-MOUSE-{n:02d}"
    saved = client.put(f"/api/invoice-imports/{body['id']}", headers=auth_headers, json={"items": items})
    assert saved.status_code == 200, saved.text
    assert saved.json()["can_approve"] is True, saved.json()["issues"]
    done = client.post(f"/api/invoice-imports/{body['id']}/approve", headers=auth_headers)
    assert done.status_code == 200, done.text
    result = done.json()
    assert result["status"] == "ASSETS_CREATED" and len(result["items"]) == 8
    assets = db.query(Asset).filter(Asset.id.in_([i["asset_id"] for i in result["items"]])).all()
    assert len(assets) == 8
    assert all(a.vendor_id == vendors["27TESTK1001A1Z1"].id and a.purchase_date == real_date(2026, 11, 12) for a in assets)
    assert sorted({str(a.purchase_cost) for a in assets}) == ["40000.00", "500.00", "9000.00"]
    assert all("INV-2026-0042" in (a.notes or "") for a in assets)
    detail = client.get(f"/api/assets/{assets[0].id}", headers=auth_headers).json()
    assert detail["source_invoice"]["invoice_no"] == "INV-2026-0042"
    assert detail["source_invoice"]["import_id"] == body["id"]
    # approving twice, or importing the same invoice number again, never makes more assets
    assert client.post(f"/api/invoice-imports/{body['id']}/approve", headers=auth_headers).status_code == 400
    assert db.query(Asset).count() == 8


# ------------------------------------------------------------------ files, access, clean-up


@pytest.mark.integration
@pytest.mark.parametrize(
    "data",
    [b"", b"just some text", b"\x89PNG\r\n\x1a\n" + b"0" * 64, b"\xff\xd8\xff\xe0" + b"0" * 64, b"MZ" + b"\x90" * 64, b"<html><script>alert(1)</script></html>"],
)
def test_anything_that_is_not_a_pdf_is_refused_and_nothing_is_stored(client: TestClient, auth_headers: dict, db: Session, data: bytes):
    response = upload(client, auth_headers, data=data, filename="invoice.pdf")
    assert response.status_code == 400, response.text
    assert "Traceback" not in response.text
    assert db.query(InvoiceImport).count() == 0 and db.query(StoredFile).count() == 0


@pytest.mark.integration
def test_a_file_over_the_size_limit_is_refused(client: TestClient, auth_headers: dict, db: Session, monkeypatch):
    monkeypatch.setattr(get_settings(), "max_upload_bytes", 4000)
    response = upload(client, auth_headers, A)
    assert response.status_code == 400 and "larger than" in response.json()["detail"]
    assert db.query(InvoiceImport).count() == 0


@pytest.mark.integration
def test_a_damaged_pdf_is_kept_for_manual_entry_with_a_plain_message(client: TestClient, auth_headers: dict):
    response = upload(client, auth_headers, data=b"%PDF-1.4\n1 0 obj\n<< /Nothing true >>\nendobj\ntrailer\n<< >>\n%%EOF", filename="broken.pdf")
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "NEEDS_MANUAL" and body["items"] == [] and body["can_approve"] is False
    assert body["error"]
    for leak in ("Traceback", "pypdf", "pdfium", "File \""):
        assert leak not in response.text


@pytest.mark.integration
def test_a_password_protected_pdf_asks_for_an_unprotected_copy(client: TestClient, auth_headers: dict):
    from pypdf import PdfReader, PdfWriter

    writer = PdfWriter()
    for page in PdfReader(io.BytesIO(pdf(A))).pages:
        writer.add_page(page)
    writer.encrypt("synthetic-test-password")
    out = io.BytesIO()
    writer.write(out)
    body = upload(client, auth_headers, data=out.getvalue(), filename="locked.pdf").json()
    assert body["status"] == "NEEDS_MANUAL" and "password" in body["error"].lower()
    assert body["invoice_no"] is None


@pytest.mark.integration
def test_a_failing_ocr_engine_is_a_message_not_an_error_page(client: TestClient, auth_headers: dict, monkeypatch):
    def boom(_data):
        raise RuntimeError("engine exploded: internal-detail-xyz")

    monkeypatch.setattr(invoice_extraction, "ocr_pdf", boom)
    response = upload(client, auth_headers, E)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "NEEDS_MANUAL" and "scanned" in body["error"]
    assert "internal-detail-xyz" not in response.text


@pytest.mark.integration
def test_ocr_writes_no_temporary_files(client: TestClient, auth_headers: dict, vendors, types, monkeypatch, tmp_path):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    body = upload(client, auth_headers, E).json()
    assert body["extraction_method"] == "ocr"
    assert list(tmp_path.iterdir()) == []


@pytest.mark.integration
def test_a_hostile_file_name_cannot_choose_where_anything_is_stored(client: TestClient, auth_headers: dict, db: Session):
    for hostile in ("../../etc/passwd.pdf", "..\\..\\windows\\system32\\x.pdf", "C:\\temp\\a.pdf", "a/b/c.pdf"):
        body = upload(client, auth_headers, data=pdf(A), filename=hostile).json()
        stored = db.get(StoredFile, body["file_id"])
        assert stored is not None
        assert not any(ch in stored.file_name for ch in "/\\:") and ".." not in stored.file_name, stored.file_name
        assert stored.storage_key.startswith("db:")  # kept in the database: no path on disk to escape to


@pytest.mark.integration
def test_only_authorised_users_can_upload_or_open_an_invoice(client: TestClient, auth_headers: dict, vendors, user_with_permissions):
    body = upload(client, auth_headers, A).json()
    assert client.post("/api/invoice-imports", files={"file": ("a.pdf", io.BytesIO(pdf(A)), "application/pdf")}).status_code == 401
    assert client.get(f"/api/invoice-imports/{body['id']}").status_code == 401
    user_with_permissions(email="assets@test.com", permissions={"assets": "write"})
    other = _login_headers(client, "assets@test.com", "UserPass123!")
    assert upload(client, other, A).status_code == 403
    assert client.get(f"/api/invoice-imports/{body['id']}", headers=other).status_code == 403
    assert client.get(f"/api/invoice-imports/{body['id']}/file", headers=other).status_code == 403
    assert client.get(f"/api/files/{body['file_id']}", headers=other).status_code == 403
    user_with_permissions(email="reader@test.com", permissions={"invoices": "read"})
    reader = _login_headers(client, "reader@test.com", "UserPass123!")
    assert client.get(f"/api/invoice-imports/{body['id']}", headers=reader).status_code == 200
    assert client.put(f"/api/invoice-imports/{body['id']}", headers=reader, json={"invoice_no": "X"}).status_code == 403
    assert client.post(f"/api/invoice-imports/{body['id']}/approve", headers=reader).status_code == 403


@pytest.mark.integration
def test_the_corpus_is_marked_synthetic_and_uses_only_placeholder_identifiers():
    from pypdf import PdfReader

    assert "SYNTHETIC" in json.loads((CORPUS / "manifest.json").read_text(encoding="utf-8"))["note"]
    for name in MANIFEST:
        if name in (E, F):
            continue  # image-only scans: their footer is part of the picture
        text = " ".join((page.extract_text() or "") for page in PdfReader(io.BytesIO(pdf(name))).pages)
        assert "SYNTHETIC TEST DOCUMENT" in text, name
    for truth in MANIFEST.values():
        for key in ("vendor_gstin", "customer_gstin"):
            assert not truth.get(key) or "TEST" in truth[key], truth


# ------------------------------------------------------------------ asset types of the company's master list
# The `types` fixture is the master list the application seeds: its keyboard type is KEYBD, not KEYBOARD.


def _type_codes(body: dict, types: dict[str, AssetType]) -> list[str | None]:
    by_id = {t.id: t.code for t in types.values()}
    return [by_id.get(item["asset_type_id"]) for item in body["items"]]


def _units_asking_for_a_type(body: dict) -> list[int]:
    return [i["line"] for i in body["issues"] if i["message"] == "Choose the asset type."]


@pytest.mark.integration
def test_each_unit_is_given_its_asset_type_from_the_master_list(client: TestClient, auth_headers: dict, vendors, types):
    a = upload(client, auth_headers, A).json()
    assert _type_codes(a, types) == ["LAPTOP"] * 2 + ["MONITOR"] * 2 + ["MOUSE"] * 4
    b = upload(client, auth_headers, B).json()
    assert _type_codes(b, types) == ["LAPTOP"] * 3 + ["KEYBD"] * 6
    assert b["items"][3]["asset_type_id"] == types["KEYBD"].id
    for body in (a, b):
        assert _units_asking_for_a_type(body) == []


@pytest.mark.integration
def test_registering_keyboards_creates_assets_of_the_keyboard_type(client: TestClient, auth_headers: dict, vendors, types, db: Session):
    body = upload(client, auth_headers, B).json()
    items = body["items"]
    for n, item in enumerate(items):
        item["serial_number"] = item["serial_number"] or f"SYN-KBD-{n:02d}"
    saved = client.put(f"/api/invoice-imports/{body['id']}", headers=auth_headers, json={"items": items})
    assert saved.status_code == 200 and saved.json()["can_approve"] is True, saved.json()["issues"]
    done = client.post(f"/api/invoice-imports/{body['id']}/approve", headers=auth_headers)
    assert done.status_code == 200, done.text
    assets = db.query(Asset).filter(Asset.id.in_([i["asset_id"] for i in done.json()["items"]])).order_by(Asset.id).all()
    assert [a.asset_type_id for a in assets] == [types["LAPTOP"].id] * 3 + [types["KEYBD"].id] * 6
    assert [a.asset_code for a in assets[3:]] == [f"AST-KEYBD-{n:05d}" for n in range(1, 7)]


@pytest.mark.integration
def test_a_kind_the_master_list_does_not_have_is_left_for_the_reviewer(client: TestClient, auth_headers: dict, vendors, types, db: Session):
    types["KEYBD"].is_active = False
    db.commit()
    body = upload(client, auth_headers, B).json()
    assert _type_codes(body, types) == ["LAPTOP"] * 3 + [None] * 6
    assert _units_asking_for_a_type(body) == [4, 5, 6, 7, 8, 9]
    assert body["can_approve"] is False
    # nothing is created in the master list to make the import pass
    assert db.query(AssetType).count() == len(types)


@pytest.mark.integration
def test_the_reviewer_s_own_choice_of_type_is_kept(client: TestClient, auth_headers: dict, vendors, types, db: Session):
    body = upload(client, auth_headers, B).json()
    items = body["items"]
    items[3]["asset_type_id"] = types["OTHER"].id  # the reviewer disagrees with the automatic choice
    for n, item in enumerate(items):
        item["serial_number"] = item["serial_number"] or f"SYN-KBD-{n:02d}"
    assert client.put(f"/api/invoice-imports/{body['id']}", headers=auth_headers, json={"items": items}).status_code == 200
    again = client.get(f"/api/invoice-imports/{body['id']}", headers=auth_headers).json()
    assert _type_codes(again, types) == ["LAPTOP"] * 3 + ["OTHER"] + ["KEYBD"] * 5
    done = client.post(f"/api/invoice-imports/{body['id']}/approve", headers=auth_headers).json()
    registered = db.get(Asset, done["items"][3]["asset_id"])
    assert registered.asset_type_id == types["OTHER"].id


@pytest.mark.integration
def test_the_type_chosen_on_add_asset_only_fills_units_the_invoice_does_not_classify(client: TestClient, auth_headers: dict, vendors, types):
    chosen = {"asset_type_id": str(types["OTHER"].id)}

    def upload_with_type(name: str) -> dict:
        response = client.post(
            "/api/invoice-imports", headers=auth_headers, data=chosen, files={"file": (name, io.BytesIO(pdf(name)), "application/pdf")}
        )
        assert response.status_code == 201, response.text
        return response.json()

    switches = upload_with_type(D)  # the reader does not classify network switches
    assert _type_codes(switches, types) == ["OTHER"] * 5
    laptops = upload_with_type(B)  # it does classify these, and the choice does not override it
    assert _type_codes(laptops, types) == ["LAPTOP"] * 3 + ["KEYBD"] * 6


@pytest.mark.integration
def test_an_item_that_is_not_one_of_the_kinds_asks_for_a_type(client: TestClient, auth_headers: dict, vendors, types):
    body = upload(client, auth_headers, D).json()
    assert _type_codes(body, types) == [None] * 5
    assert _units_asking_for_a_type(body) == [1, 2, 3, 4, 5]


@pytest.mark.integration
def test_the_bill_autofill_compares_the_kind_with_the_chosen_type_and_not_with_its_code(client: TestClient, auth_headers: dict, types):
    def autofill(type_code: str) -> dict:
        response = client.post(
            "/api/invoice-imports/autofill",
            headers=auth_headers,
            data={"asset_type_id": str(types[type_code].id)},
            files={"file": (B, io.BytesIO(pdf(B)), "application/pdf")},
        )
        assert response.status_code == 200, response.text
        return response.json()

    keyboard = autofill("KEYBD")  # the bill lists laptops first; the keyboard line is the one that fits the chosen type
    assert (keyboard["fields"]["brand"], keyboard["fields"]["model"]) == ("Logitech", "K120")
    assert not any("reads as a" in note for note in keyboard["notes"])
    laptop = autofill("LAPTOP")
    assert laptop["fields"]["brand"] == "Lenovo"
    assert not any("reads as a" in note for note in laptop["notes"])
    mouse = autofill("MOUSE")  # nothing on the bill is a mouse: the warning is genuine
    assert any("reads as a" in note and "mouse" in note for note in mouse["notes"])


# ------------------------------------------------------ what the bill autofill and the import read from each item


def _autofill(client: TestClient, headers: dict, name: str, type_id: int) -> dict:
    response = client.post(
        "/api/invoice-imports/autofill",
        headers=headers,
        data={"asset_type_id": str(type_id)},
        files={"file": (name, io.BytesIO(pdf(name)), "application/pdf")},
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.integration
@pytest.mark.parametrize(
    "name, code, brand, model, cost, serial, warranty",
    [
        (A, "LAPTOP", "Dell", "Latitude 5450", "40000.00", "ZK4A1001", 36),
        (A, "MONITOR", "Dell", "P2422H", "9000.00", "CNKA2001", 36),  # the monitor's serial, not the laptop's
        (A, "MOUSE", "Logitech", "M221", "500.00", None, None),  # the bill prints no serial or warranty for the mice
        (B, "LAPTOP", "Lenovo", "ThinkPad E14 Gen 5", "55000.00", "PF3A0001", 36),
        (B, "KEYBD", "Logitech", "K120", "650.00", None, None),  # the laptop's serial is not a keyboard's
        (C, "MONITOR", "HP", "P24h G5", "8950.00", "CNC5TEST01", 36),
        (G, "MONITOR", "Dell", "P2422H", "10000.00", "CNKB3001", 36),
        (E, "LAPTOP", "Lenovo", "IdeaPad Slim 3", "33500.00", "PFE5SCAN01", 12),  # a scan, read with OCR
    ],
)
def test_the_bill_autofill_fills_the_serial_and_warranty_of_the_line_it_chose(
    client: TestClient, auth_headers: dict, types, name, code, brand, model, cost, serial, warranty
):
    fields = _autofill(client, auth_headers, name, types[code].id)["fields"]
    assert (fields["brand"], fields["model"], fields["purchase_cost"]) == (brand, model, cost)
    assert fields.get("serial_number") == serial
    assert fields.get("warranty_months") == warranty


@pytest.mark.integration
def test_the_bill_autofill_says_when_no_line_matches_the_chosen_type(client: TestClient, auth_headers: dict, types):
    switches = _autofill(client, auth_headers, D, types["LAPTOP"].id)
    assert any("No line on this bill matches the selected asset type (Laptop)" in note for note in switches["notes"])
    assert switches["fields"]["brand"] == "TP-Link"  # still filled in, for the person to check
    assert switches["fields"]["serial_number"] == "TPL24D7001" and switches["fields"]["warranty_months"] == 36
    for name, code in ((A, "LAPTOP"), (A, "MOUSE"), (B, "KEYBD")):
        notes = _autofill(client, auth_headers, name, types[code].id)["notes"]
        assert not any("matches the selected asset type" in note for note in notes), (name, code)


@pytest.mark.integration
def test_a_serial_printed_under_another_item_is_pointed_out_and_not_filled_in(client: TestClient, auth_headers: dict, types):
    mouse = _autofill(client, auth_headers, A, types["MOUSE"].id)
    assert "serial_number" not in mouse["fields"]
    assert any("printed under other items" in note for note in mouse["notes"])


@pytest.mark.integration
def test_each_unit_carries_the_warranty_its_invoice_line_states(client: TestClient, auth_headers: dict, vendors, types):
    def units(name: str) -> tuple[list, list[int]]:
        body = upload(client, auth_headers, name).json()
        missing = [i["line"] for i in body["issues"] if i["field"] == "warranty_months"]
        return [item["warranty_months"] for item in body["items"]], missing

    assert units(A) == ([36] * 4 + [None] * 4, [5, 6, 7, 8])  # the four mice state none: only they are reported
    assert units(B) == ([36] * 3 + [None] * 6, [4, 5, 6, 7, 8, 9])
    assert units(D) == ([36] * 2 + [12] * 3, [])
    assert units(J) == ([24] * 10, [])
