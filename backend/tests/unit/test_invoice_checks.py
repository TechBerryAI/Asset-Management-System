"""The invoice's own arithmetic (plan item 6): quantity x rate, lines vs taxable value, tax lines vs tax total,
taxable value + tax vs invoice total. A disagreement is reported with the values it is about; nothing is corrected."""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest

from app.services.invoice_import import _arithmetic

D = Decimal


def run(*, extracted: dict[str, Any] | None = None, **values: Any):
    row = SimpleNamespace(
        extracted=extracted or {}, subtotal=None, grand_total=None, cgst=None, sgst=None, igst=None, tax_total=None
    )
    for key, value in values.items():
        setattr(row, key, D(value) if isinstance(value, str) else value)
    issues: list[dict[str, Any]] = []

    def add(level, field, message, line=None, fields=None):
        issues.append({"level": level, "field": field, "fields": fields or [field], "message": message})

    return _arithmetic(row, add), issues


def fields_of(issues):
    return [set(i["fields"]) for i in issues]


@pytest.mark.unit
def test_a_consistent_cgst_sgst_invoice_raises_nothing():
    compared, issues = run(
        subtotal="100000.00", cgst="9000.00", sgst="9000.00", tax_total="18000.00", grand_total="118000.00",
        extracted={"header": {"cgst_rate": "9", "sgst_rate": "9"}},
    )
    assert compared is True and issues == []


@pytest.mark.unit
def test_a_consistent_igst_invoice_with_round_off_raises_nothing():
    compared, issues = run(
        subtotal="20449.75", igst="3680.96", tax_total="3680.96", grand_total="24131.00",
        extracted={"header": {"igst_rate": "18", "round_off": "0.29"}},
    )
    assert compared is True and issues == []


@pytest.mark.unit
def test_a_consistent_invoice_without_tax_raises_nothing():
    compared, issues = run(subtotal="2050.00", grand_total="2050.00")
    assert compared is True and issues == []


@pytest.mark.unit
def test_total_that_is_not_taxable_plus_tax_is_reported_and_names_its_values():
    compared, issues = run(subtotal="50000.00", cgst="4500.00", sgst="4500.00", tax_total="9000.00", grand_total="59500.00")
    assert compared is True
    [issue] = issues
    assert issue["level"] == "warning" and issue["field"] == "grand_total"
    assert {"grand_total", "subtotal", "tax_total"} <= set(issue["fields"])
    assert "59,000.00" in issue["message"] and "59,500.00" in issue["message"]


@pytest.mark.unit
def test_tax_lines_that_do_not_add_up_to_the_tax_total_are_reported():
    _, issues = run(subtotal="50000.00", cgst="4800.00", sgst="4500.00", tax_total="9000.00", grand_total="59000.00")
    assert {"tax_total", "cgst", "sgst"} in fields_of(issues)


@pytest.mark.unit
def test_cgst_and_sgst_must_be_equal():
    _, issues = run(subtotal="50000.00", cgst="4800.00", sgst="4500.00", tax_total="9300.00", grand_total="59300.00")
    assert {"cgst", "sgst"} in fields_of(issues)


@pytest.mark.unit
def test_igst_together_with_cgst_or_sgst_is_reported():
    _, issues = run(subtotal="1000.00", igst="180.00", cgst="90.00", tax_total="270.00", grand_total="1270.00")
    assert {"igst", "cgst", "sgst"} in fields_of(issues)


@pytest.mark.unit
def test_a_tax_amount_that_is_not_its_rate_times_the_taxable_value_is_reported():
    _, issues = run(
        subtotal="50000.00", cgst="4800.00", sgst="4800.00", tax_total="9600.00", grand_total="59600.00",
        extracted={"header": {"cgst_rate": "9", "sgst_rate": "9"}},
    )
    assert {"cgst", "subtotal"} in fields_of(issues) and {"sgst", "subtotal"} in fields_of(issues)


@pytest.mark.unit
def test_the_tolerance_is_one_rupee_either_way():
    assert run(subtotal="1000.00", tax_total="180.00", grand_total="1180.99")[1] == []
    assert run(subtotal="1000.00", tax_total="180.00", grand_total="1181.01")[1] != []


@pytest.mark.unit
def test_when_the_taxable_value_was_not_read_the_tax_rate_implies_it_for_the_comparison_only():
    # IGST 12,015.00 at 18% implies 66,750.00 taxable; 66,750.00 + 12,015.00 = 78,765.00, not 76,765.00
    compared, issues = run(
        igst="12015.00", tax_total="12015.00", grand_total="76765.00", extracted={"header": {"igst_rate": "18"}}
    )
    assert compared is True
    assert any(i["field"] == "grand_total" and "implied" in i["message"] for i in issues)
    # ... and the implied figure is never stored
    assert all(set(i["fields"]) <= {"grand_total", "tax_total", "subtotal", "items", "igst"} for i in issues)


@pytest.mark.unit
def test_nothing_to_compare_means_nothing_reported_and_not_compared():
    assert run() == (False, [])
    assert run(grand_total="1000.00") == (False, [])
    assert run(subtotal="1000.00", extracted={"lines": []})[1] == []


@pytest.mark.unit
def test_a_line_whose_amount_is_not_quantity_times_rate_is_reported():
    _, issues = run(
        subtotal="1000.00", grand_total="1000.00",
        extracted={"lines": [{"quantity": 2, "unit_price": "400.00", "amount": "1000.00"}]},
    )
    assert any("Item 1" in i["message"] and "800.00" in i["message"] for i in issues)


@pytest.mark.unit
def test_a_line_discount_that_explains_the_difference_is_accepted():
    compared, issues = run(
        subtotal="156750.00", grand_total="156750.00",
        extracted={"lines": [{"quantity": 3, "unit_price": "55000.00", "amount": "156750.00", "discount_pct": "5"}]},
    )
    assert issues == [] and compared is True


@pytest.mark.unit
def test_items_that_add_up_to_less_than_the_taxable_value_are_reported_as_a_possible_service_or_missed_item():
    _, issues = run(
        subtotal="10000.00", grand_total="10000.00",
        extracted={"lines": [{"quantity": 1, "unit_price": "4000.00", "amount": "4000.00"}, {"quantity": 1, "unit_price": "5000.00", "amount": "5000.00"}]},
    )
    [issue] = issues
    assert issue["field"] == "items" and set(issue["fields"]) == {"items"}
    assert "1,000.00 less" in issue["message"] and "service or freight" in issue["message"]


@pytest.mark.unit
def test_items_that_add_up_to_more_than_the_taxable_value_are_reported_against_the_taxable_value():
    _, issues = run(
        subtotal="8000.00", grand_total="8000.00",
        extracted={"lines": [{"quantity": 1, "unit_price": "4000.00", "amount": "4000.00"}, {"quantity": 1, "unit_price": "5000.00", "amount": "5000.00"}]},
    )
    assert {"subtotal", "items"} in fields_of(issues)


@pytest.mark.unit
def test_a_whole_bill_discount_is_taken_off_the_lines_before_comparing():
    _, issues = run(
        subtotal="9000.00", grand_total="9000.00",
        extracted={
            "header": {"discount": "1000.00"},
            "lines": [{"quantity": 1, "unit_price": "10000.00", "amount": "10000.00"}],
        },
    )
    assert issues == []
