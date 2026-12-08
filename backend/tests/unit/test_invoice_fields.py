"""Which value goes into which field (plan item 6). No database, no PDF: text in, header fields out.

Each case is a few printed lines. The point is that one printed value reaches exactly one field, so a reader
change cannot swap invoice number and PO number, taxable value and tax, CGST and SGST, tax total and grand total,
or vendor and customer.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.services.invoice_extraction import (
    OCR_POOR_SCAN,
    Extraction,
    _thousands_comma,
    _THOUSANDS_DOT,
    apply_ocr_scores,
    extract,
    parse_date,
    respace_ocr,
    rule_based,
)

D = Decimal

STANDARD = """\
Kestrelon Demo Traders Pvt Ltd
GSTIN: 27TESTK1001A1Z1
Invoice No: INV-2026-0042           Invoice Date: 12-Nov-2026
PO No: PO-2026-1187                 Due Date: 27-Nov-2026
Bill To
Orchid Test Industries Pvt Ltd
GSTIN: 27TESTC9001F1Z6
Sub Total                         100,000.00
CGST 9%                             9,000.00
SGST 9%                             9,000.00
Total Tax                          18,000.00
Grand Total                     ₹1,18,000.00
"""


def read(text: str) -> Extraction:
    return rule_based(text)


@pytest.mark.unit
def test_one_printed_value_reaches_exactly_one_field():
    h = read(STANDARD).header
    assert h["invoice_no"] == "INV-2026-0042"
    assert h["po_number"] == "PO-2026-1187"
    assert h["invoice_date"] == date(2026, 11, 12)
    assert h["due_date"] == date(2026, 11, 27)
    assert h["subtotal"] == D("100000.00")
    assert (h["cgst"], h["sgst"]) == (D("9000.00"), D("9000.00"))
    assert h["tax_total"] == D("18000.00")
    assert h["grand_total"] == D("118000.00")
    assert h["currency"] == "INR"
    assert h["vendor_gstin"] == "27TESTK1001A1Z1"
    assert h["customer_gstin"] == "27TESTC9001F1Z6"
    assert h["vendor_name"] == "Kestrelon Demo Traders Pvt Ltd"
    assert h["customer_name"] == "Orchid Test Industries Pvt Ltd"
    # No value is read into a second field, and no field takes another's value.
    assert len({h["invoice_no"], h["po_number"]}) == 2
    assert len({h["subtotal"], h["tax_total"], h["grand_total"]}) == 3
    assert h["vendor_name"] != h["customer_name"] and h["vendor_gstin"] != h["customer_gstin"]
    assert "igst" not in h


@pytest.mark.unit
@pytest.mark.parametrize(
    "line, expected",
    [
        ("Invoice No: INV-2026-0042", "INV-2026-0042"),
        ("Invoice No.: INV-2026-0042", "INV-2026-0042"),
        ("Invoice Number - INV-2026-0042", "INV-2026-0042"),
        ("Invoice #: INV-2026-0042", "INV-2026-0042"),
        ("Tax Invoice No: TI/26/0099", "TI/26/0099"),
        ("Bill No: B-77/26", "B-77/26"),
    ],
)
def test_invoice_number_labels(line, expected):
    h = read(line + "\nPO No: PO-9999\nGrand Total: 1,000.00\n").header
    assert h["invoice_no"] == expected
    assert h["po_number"] == "PO-9999"


@pytest.mark.unit
@pytest.mark.parametrize(
    "line, expected",
    [
        ("PO No: PO-2026-1187", "PO-2026-1187"),
        ("P.O. No: 4500012345", "4500012345"),
        ("PO Reference: ORC/PO/2026/771", "ORC/PO/2026/771"),
        ("Purchase Order No.: PO-77/2026", "PO-77/2026"),
        ("Buyer's Order No: BO-12", "BO-12"),
        ("Buyer's Order No. / PO Ref: BO-12", "BO-12"),
        ("Customer PO: CP-88", "CP-88"),
    ],
)
def test_po_number_labels_never_become_the_invoice_number(line, expected):
    h = read("Invoice No: INV-1001\n" + line + "\nGrand Total: 1,000.00\n").header
    assert h["po_number"] == expected
    assert h["invoice_no"] == "INV-1001"


@pytest.mark.unit
def test_a_reference_without_an_invoice_label_is_not_the_invoice_number():
    h = read("Reference No: R-5555\nPO No: PO-1\nInvoice Date: 12-11-2026\nGrand Total: 5,000.00\n").header
    assert "invoice_no" not in h
    assert h["po_number"] == "PO-1"


@pytest.mark.unit
def test_a_label_with_no_value_does_not_take_the_next_label_as_its_value():
    h = read("Invoice No:\nInvoice Date: 12-Nov-2026\nPO No: PO-1\nGrand Total: 5,000.00\n").header
    assert "invoice_no" not in h
    assert h["invoice_date"] == date(2026, 11, 12)


@pytest.mark.unit
def test_dates_are_told_apart_by_their_labels():
    text = "Order Date: 01-Nov-2026\nInvoice Date: 12-Nov-2026\nDue Date: 27-Nov-2026\nDelivery Date: 15-Nov-2026\nInvoice No: A-100\n"
    h = read(text).header
    assert h["invoice_date"] == date(2026, 11, 12)
    assert h["due_date"] == date(2026, 11, 27)


@pytest.mark.unit
def test_a_bare_date_is_the_invoice_date_but_never_the_due_date():
    h = read("Invoice No: A-100\nDate: 12/11/2026\nDue Date: 27/11/2026\n").header
    assert h["invoice_date"] == date(2026, 11, 12)
    assert h["due_date"] == date(2026, 11, 27)


@pytest.mark.unit
@pytest.mark.parametrize(
    "text, day",
    [
        ("12-Nov-2026", date(2026, 11, 12)),
        ("12/11/2026", date(2026, 11, 12)),
        ("12.11.2026", date(2026, 11, 12)),
        ("2026-11-12", date(2026, 11, 12)),
        ("Nov 12, 2026", date(2026, 11, 12)),
        ("12th November 2026", date(2026, 11, 12)),
        ("12-11-26", date(2026, 11, 12)),
        ("21.11.20 26", date(2026, 11, 21)),  # a space inside the year, as OCR sometimes gives
    ],
)
def test_date_formats(text, day):
    assert parse_date(text) == day


@pytest.mark.unit
@pytest.mark.parametrize("text", ["32-13-2026", "2026-02-30", "not a date", "", None, "12/13/2026"])
def test_an_impossible_date_is_not_read(text):
    assert parse_date(text) is None


@pytest.mark.unit
def test_igst_only_leaves_cgst_and_sgst_empty():
    text = "Invoice No: A-1\nTaxable Value 66,750.00\nIGST (18%) 12,015.00\nTotal GST 12,015.00\nTotal Amount Payable 78,765.00\n"
    h = read(text).header
    assert h["subtotal"] == D("66750.00")
    assert h["igst"] == D("12015.00") and h["igst_rate"] == D("18")
    assert h["tax_total"] == D("12015.00")
    assert h["grand_total"] == D("78765.00")
    assert "cgst" not in h and "sgst" not in h


@pytest.mark.unit
def test_taxable_value_wins_over_the_gross_sub_total_when_there_is_a_discount():
    text = "Invoice No: A-1\nSub Total 168,900.00\nDiscount 8,250.00\nTaxable Value 160,650.00\nCGST 9% 14,458.50\nSGST 9% 14,458.50\nGrand Total 189,567.00\n"
    h = read(text).header
    assert h["subtotal"] == D("160650.00")
    assert h["gross_subtotal"] == D("168900.00")
    assert h["discount"] == D("8250.00")


@pytest.mark.unit
@pytest.mark.parametrize(
    "label",
    ["Grand Total", "Total Amount Payable", "Invoice Total", "Net Payable", "Amount Payable", "Total Invoice Value"],
)
def test_grand_total_labels_are_the_grand_total_not_the_taxable_or_the_tax(label):
    h = read(f"Invoice No: A-1\nTaxable Value 1,000.00\nTotal Tax 180.00\n{label} 1,180.00\n").header
    assert h["grand_total"] == D("1180.00")
    assert h["subtotal"] == D("1000.00")
    assert h["tax_total"] == D("180.00")


@pytest.mark.unit
def test_a_percentage_is_never_read_as_an_amount():
    h = read("Invoice No: A-1\nTaxable Value 50,000.00\nCGST @ 9% 4,500.00\nSGST @ 9% 4,500.00\nGrand Total 59,000.00\n").header
    assert (h["cgst"], h["sgst"]) == (D("4500.00"), D("4500.00"))
    assert (h["cgst_rate"], h["sgst_rate"]) == (D("9"), D("9"))


@pytest.mark.unit
def test_the_tax_total_is_the_sum_of_its_parts_only_when_it_is_not_printed_and_is_then_marked_low():
    r = read("Invoice No: A-1\nTaxable Value 50,000.00\nCGST 9% 4,500.00\nSGST 9% 4,500.00\nGrand Total 59,000.00\n")
    assert r.header["tax_total"] == D("9000.00")
    assert r.confidence["tax_total"] == "low"


@pytest.mark.unit
@pytest.mark.parametrize(
    "text, code",
    [
        ("Grand Total ₹ 1,000.00", "INR"),
        ("Grand Total Rs. 1,000.00", "INR"),
        ("Grand Total $ 1,000.00", "USD"),
        ("Total USD 1,000.00", "USD"),
        ("Grand Total € 1,000.00", "EUR"),
        ("Currency: GBP\nGrand Total 1,000.00", "GBP"),
    ],
)
def test_currency_comes_from_what_the_invoice_prints(text, code):
    assert read("Invoice No: A-1\n" + text + "\n").header["currency"] == code


@pytest.mark.unit
def test_an_invoice_with_no_currency_mark_does_not_claim_one():
    assert "currency" not in read("Invoice No: A-1\nGrand Total 1,000.00\n").header


@pytest.mark.unit
def test_a_gstin_without_a_mark_means_rupees():
    assert read("GSTIN: 27TESTK1001A1Z1\nInvoice No: A-1\nGrand Total 1,000.00\n").header["currency"] == "INR"


@pytest.mark.unit
def test_the_buyers_gstin_is_never_taken_for_the_vendors():
    text = "Bill To\nOrchid Test Industries Pvt Ltd\nGSTIN: 27TESTC9001F1Z6\n\nKestrelon Demo Traders Pvt Ltd\nGSTIN: 27TESTK1001A1Z1\nInvoice No: A-1\n"
    h = read(text).header
    assert h["customer_gstin"] == "27TESTC9001F1Z6"
    assert h["vendor_gstin"] == "27TESTK1001A1Z1"


@pytest.mark.unit
def test_buyers_order_number_is_not_mistaken_for_the_buyer():
    text = "Kestrelon Demo Traders Pvt Ltd\nBuyer's Order No: BO-12      Invoice No: A-1\nBill To\nOrchid Test Industries Pvt Ltd\n"
    h = read(text).header
    assert h["customer_name"] == "Orchid Test Industries Pvt Ltd"
    assert h["po_number"] == "BO-12"


@pytest.mark.unit
def test_round_off_is_kept_with_its_sign():
    h = read("Invoice No: A-1\nTaxable Value 20,449.75\nIGST 18% 3,680.96\nRound Off (+) 0.29\nGrand Total 24,131.00\n").header
    assert h["round_off"] == D("0.29")
    h = read("Invoice No: A-1\nTaxable Value 20,449.75\nIGST 18% 3,680.96\nRound Off (-) 0.29\nGrand Total 24,130.42\n").header
    assert h["round_off"] == D("-0.29")


@pytest.mark.unit
def test_nothing_is_invented_for_a_missing_value():
    r = read("Invoice Date: 12-Nov-2026\nGrand Total 1,000.00\nGSTIN: 27TESTK1001A1Z1\n")
    for key in ("invoice_no", "po_number", "cgst", "sgst", "igst", "due_date", "subtotal"):
        assert key not in r.header, key


# ---------------------------------------------------------------- OCR clean-up and scores


@pytest.mark.unit
@pytest.mark.parametrize(
    "scanned, fixed",
    [
        ("12.015.00", "12,015.00"),
        ("52.000.00", "52,000.00"),
        ("1.18.000.00", "1,18,000.00"),
        ("Total 76.765.00", "Total 76,765.00"),
    ],
)
def test_a_thousands_comma_that_ocr_read_as_a_full_stop_is_put_back(scanned, fixed):
    assert _THOUSANDS_DOT.sub(_thousands_comma, scanned) == fixed
    assert fixed in respace_ocr(scanned)


@pytest.mark.unit
@pytest.mark.parametrize("text", ["21.11.2026", "21.11.26", "1.5.00", "version 1.2.30", "58,900.00"])
def test_dates_and_ordinary_numbers_are_left_alone(text):
    assert respace_ocr(text) == text


@pytest.mark.unit
def test_a_low_ocr_score_marks_the_value_low_but_does_not_change_it():
    r = Extraction(text="", method="ocr")
    r.header = {"invoice_no": "INV-2026-0042", "grand_total": D("118000.00")}
    r.confidence = {"invoice_no": "high", "grand_total": "high"}
    r.raw = {"invoice_no": "INV-2026-0042", "grand_total": "1,18,000.00"}
    r.ocr_boxes = [("Invoice No INV-2026-0042", 0.60), ("Grand Total 1,18,000.00", 0.99), ("filler", 0.99)] * 5
    apply_ocr_scores(r)
    assert r.confidence["invoice_no"] == "low" and r.confidence["grand_total"] == "high"
    assert r.header["invoice_no"] == "INV-2026-0042"
    assert r.ocr_scores["invoice_no"] == 0.6


def _read_by_ocr(number: str) -> Extraction:
    r = Extraction(text="", method="ocr")
    r.header, r.confidence, r.raw = {"invoice_no": number}, {"invoice_no": "high"}, {"invoice_no": number}
    r.ocr_boxes = [(number, 0.99)] * 5
    apply_ocr_scores(r)
    return r


@pytest.mark.unit
@pytest.mark.parametrize("number", ["INV-2O26-0042", "INV-2026-OO42", "INV-2026-l042", "SN-B123", "AB1CD"])
def test_a_letter_that_ocr_confuses_with_a_digit_inside_a_reference_is_flagged(number):
    assert _read_by_ocr(number).confidence["invoice_no"] == "low"


@pytest.mark.unit
@pytest.mark.parametrize(
    "number",
    ["INV-2026-0042", "PO-2026-1187", "PMI/26-27/0188", "OSE/26-27/1244", "BDC-2611-0555", "VTS-26-00317", "4500012345", "Q-8841", "LSS-PO-7712"],
)
def test_ordinary_references_read_with_a_good_score_stay_high(number):
    assert _read_by_ocr(number).confidence["invoice_no"] == "high"


@pytest.mark.unit
def test_a_poor_scan_marks_every_value_low_even_the_ones_the_engine_liked():
    r = Extraction(text="", method="ocr")
    r.header = {"invoice_no": "A-1", "grand_total": D("100.00")}
    r.confidence = {"invoice_no": "high", "grand_total": "high"}
    r.raw = {"invoice_no": "A-1", "grand_total": "100.00"}
    r.ocr_boxes = [("A-1", 0.99), ("100.00", 0.99)] + [("x", 0.5)] * 20
    apply_ocr_scores(r)
    assert r.ocr_mean is not None and r.ocr_mean < OCR_POOR_SCAN
    assert set(r.confidence.values()) == {"low"}


@pytest.mark.unit
def test_a_clean_scan_keeps_its_confidence():
    r = Extraction(text="", method="ocr")
    r.header, r.confidence, r.raw = {"invoice_no": "INV-2026-0042"}, {"invoice_no": "high"}, {"invoice_no": "INV-2026-0042"}
    r.ocr_boxes = [("INV-2026-0042", 0.99)] * 10
    apply_ocr_scores(r)
    assert r.confidence["invoice_no"] == "high"
    assert r.ocr_mean == 0.99


# ---------------------------------------------------------------- files that cannot be read


@pytest.mark.unit
def test_a_damaged_pdf_gives_a_message_not_a_crash():
    result = extract(b"%PDF-1.4\n1 0 obj\n<< /Broken true >>\nthis is not a pdf\n")
    assert result.error and "could not be opened" in result.error
    assert result.header == {} and result.lines == []
    assert "Traceback" not in result.error


@pytest.mark.unit
def test_random_bytes_give_a_message_not_a_crash():
    assert extract(b"%PDF-" + bytes(range(256)) * 4).error


@pytest.mark.unit
def test_a_password_protected_pdf_says_so():
    import io

    from pypdf import PdfReader, PdfWriter

    from tests.integration.test_invoice_import import invoice_pdf

    writer = PdfWriter()
    for page in PdfReader(io.BytesIO(invoice_pdf())).pages:
        writer.add_page(page)
    writer.encrypt("secret-for-test")
    out = io.BytesIO()
    writer.write(out)
    result = extract(out.getvalue())
    assert result.error and "password" in result.error.lower()
    assert result.header == {}


@pytest.mark.unit
def test_a_failing_ocr_engine_is_reported_not_raised(monkeypatch):
    from app.services import invoice_extraction as module
    from tests.integration.test_invoice_import import blank_pdf

    def boom(_data):
        raise RuntimeError("engine exploded: secret-detail")

    monkeypatch.setattr(module, "ocr_pdf", boom)
    result = extract(blank_pdf())
    assert result.error and "scanned" in result.error
    assert "secret-detail" not in result.error
