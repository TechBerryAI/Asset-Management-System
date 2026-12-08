"""What each item of an invoice carries: its warranty and the serial numbers printed under it (plan item 6).

No database, no PDF: text in, items out. The bill autofill fills one item into the Add asset form, so the warranty
and the serial number it shows must be the ones printed under that item, never those of the item above or below.
"""

from __future__ import annotations

import pytest

from app.models.asset import AssetType
from app.services.invoice_autofill import _line_note, _serial_for
from app.services.invoice_extraction import ExtractedLine, rule_based

# The serial numbers and the warranty are written under each item, and a warranty statement starts with a number.
STANDARD = """\
Invoice No: INV-1                          Invoice Date: 12/11/2026
#   Description                                              HSN/SAC     Qty          Rate       Amount
 1  Dell Latitude 5450 Laptop, Intel Core i5-1335U, 16 GB    84713010  2 Nos     40,000.00     80,000.00
    RAM, 512 GB SSD
    Serial Numbers: ZK4A1001, ZK4A1002
    3 Years on-site warranty
 2  Dell P2422H 24 inch Monitor                              85285200  2 Nos      9,000.00     18,000.00
    Serial Numbers: CNKA2001, CNKA2002
    3 Years warranty
 3  Logitech M221 Wireless Mouse                             84716060  4 Nos        500.00      2,000.00
                                                                     Sub Total             1,00,000.00
                                                                     Grand Total           1,18,000.00
"""

# The description carries on in a line of its own ("Switch"), and the serial numbers and warranty come after it.
CONTINUED = """\
Invoice No: OSE-1                          Invoice Date: 2026-11-18
 #  Description of goods               HSN/SAC     Qty        Rate        Taxable
 1  TP-Link TL-SG1024D 24-Port Gigabit  85176290  2 Nos    7,449.50     14,899.00
    Switch
    Serial No: TPL24D7001, TPL24D7002
    3 Years warranty
 2  Netgear GS308 8-Port Gigabit      85176290   3 Nos     1,850.25      5,550.75
    Switch
    Serial No: NGR308A01, NGR308A02, NGR308A03
    1 Year warranty
                                                    Sub Total                            20,449.75
"""


def facts(text: str) -> list[tuple[str | None, int | None, list[str]]]:
    return [(line.model, line.warranty_months, line.serials) for line in rule_based(text).lines]


def test_each_item_gets_the_warranty_written_under_it():
    assert [(m, w) for m, w, _ in facts(STANDARD)] == [("Latitude 5450", 36), ("P2422H", 36), ("M221", None)]


def test_an_item_without_a_warranty_does_not_take_the_one_above():
    assert facts(STANDARD)[2][1] is None


def test_each_item_keeps_the_serial_numbers_printed_under_it():
    assert [s for _, _, s in facts(STANDARD)] == [["ZK4A1001", "ZK4A1002"], ["CNKA2001", "CNKA2002"], []]


def test_a_description_that_carries_on_in_its_own_line_does_not_lose_the_warranty_or_serials():
    assert facts(CONTINUED) == [
        ("TL-SG1024D 24-Port Gigabit", 36, ["TPL24D7001", "TPL24D7002"]),
        ("GS308 8-Port Gigabit", 12, ["NGR308A01", "NGR308A02", "NGR308A03"]),
    ]


@pytest.mark.parametrize("statement, months", [("3 Years on-site warranty", 36), ("36 months warranty", 36), ("1 Year warranty", 12), ("Warranty: 24 months", 24)])
def test_the_ways_a_warranty_is_written(statement: str, months: int):
    text = STANDARD.replace("3 Years on-site warranty", statement)
    assert rule_based(text).lines[0].warranty_months == months


# ------------------------------------------------------------- which item the autofill uses

LAPTOP = AssetType(code="LAPTOP", name="Laptop")
KEYBOARD = AssetType(code="KEYBD", name="KEYBOARD")
PRINTER = AssetType(code="PRINTER", name="Printer")


def line(model: str, kind: str | None, serials: list[str] | None = None, brand: str = "Acme") -> ExtractedLine:
    return ExtractedLine(description=f"{brand} {model}", quantity=1, unit_price=None, amount=None, brand=brand, model=model, type_code=kind, serials=serials or [])


def test_the_serial_is_the_one_printed_under_the_item_that_was_filled_in():
    lines = [line("L1", "LAPTOP", ["ZK1"]), line("M1", "MONITOR", ["CN1"])]
    assert _serial_for(lines[1], lines, ["ZK1", "CN1"]) == "CN1"


def test_a_serial_printed_under_another_item_is_never_used():
    lines = [line("L1", "LAPTOP", ["ZK1"]), line("K1", "KEYBOARD")]
    assert _serial_for(lines[1], lines, ["ZK1"]) is None


def test_when_serials_are_listed_apart_from_the_items_the_first_belongs_to_the_first_item_only():
    lines = [line("L1", "LAPTOP"), line("K1", "KEYBOARD")]
    assert _serial_for(lines[0], lines, ["ZK1", "ZK2"]) == "ZK1"
    assert _serial_for(lines[1], lines, ["ZK1", "ZK2"]) is None


def test_a_bill_with_one_item_gives_that_item_the_first_serial():
    only = line("L1", "LAPTOP")
    assert _serial_for(only, [only], ["ZK1"]) == "ZK1"


def test_the_choice_of_an_item_is_pointed_out_when_nothing_on_the_bill_matches_the_type():
    switches = [line("SW1", None), line("SW2", None)]
    note = _line_note(switches, switches[0], LAPTOP)
    assert note and "No line on this bill matches the selected asset type (Laptop)" in note and "Acme SW1" in note


def test_an_unrecognised_kind_with_one_item_on_the_bill_is_not_a_guess():
    only = [line("HP-1", None)]
    assert _line_note(only, only[0], PRINTER) is None  # the bill has one item and the reader has no word for printers


def test_an_unrecognised_kind_with_several_items_is_a_guess():
    several = [line("HP-1", None), line("HP-2", None)]
    assert _line_note(several, several[0], PRINTER) is not None


def test_several_lines_of_the_chosen_kind_are_pointed_out():
    lines = [line("L1", "LAPTOP"), line("L2", "LAPTOP")]
    note = _line_note(lines, lines[0], LAPTOP)
    assert note and "2 Laptop lines" in note and "Acme L1" in note


def test_the_matching_line_needs_no_note():
    lines = [line("L1", "LAPTOP"), line("K1", "KEYBOARD")]
    assert _line_note(lines, lines[1], KEYBOARD) is None
    assert _line_note(lines, lines[0], LAPTOP) is None
