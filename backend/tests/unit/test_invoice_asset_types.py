"""Which asset type an item read from an invoice is registered as (plan item 6 refinement).

The reader names a few kinds of item (LAPTOP, DESKTOP, MONITOR, MOUSE, KEYBOARD). The company's master list of
asset types uses its own codes: the keyboard type is KEYBD (named KEYBOARD). These tests use the master list the
application seeds, not a list made up for the test, so a kind that does not reach its real type fails here.
"""

from __future__ import annotations

import pytest

from app.models.asset import AssetType
from app.seed import ASSET_TYPES, _new_asset_type
from app.services.invoice_asset_types import KIND_CODES, kind_is_type, match_type
from app.services.invoice_extraction import TYPE_KEYWORDS, _is_product, _type_code

# The kind the reader names -> the code of the type it must land on in the seeded master list.
EXPECTED = {"LAPTOP": "LAPTOP", "DESKTOP": "DESKTOP", "MONITOR": "MONITOR", "MOUSE": "MOUSE", "KEYBOARD": "KEYBD"}


def master(*extra: tuple[str, str], inactive: tuple[str, ...] = (), without: tuple[str, ...] = ()) -> list[AssetType]:
    rows = [_new_asset_type(code, name) for code, name in [*ASSET_TYPES, *extra] if code not in without]
    for row in rows:
        row.is_active = row.code not in inactive
    return rows


def test_the_list_above_covers_every_kind_the_reader_can_name():
    """A kind added to the reader without a mapping test fails here."""
    assert {kind for kind, _ in TYPE_KEYWORDS} == set(EXPECTED)


@pytest.mark.parametrize("kind, code", sorted(EXPECTED.items()))
def test_every_kind_lands_on_its_type_in_the_seeded_master_list(kind: str, code: str):
    found = match_type(master(), kind)
    assert found is not None and found.code == code, (kind, found and found.code)


def test_the_keyboard_is_the_one_whose_code_differs_from_the_reader_s_word():
    assert [kind for kind, code in EXPECTED.items() if kind != code] == ["KEYBOARD"]
    assert match_type(master(), "KEYBOARD").code == "KEYBD"  # type: ignore[union-attr]
    assert match_type(master(), "Keyboard").code == "KEYBD"  # type: ignore[union-attr]
    assert match_type(master(), " keyboard ").code == "KEYBD"  # type: ignore[union-attr]


def test_the_known_alternative_codes_are_codes_of_the_seeded_list():
    seeded = {code for code, _ in ASSET_TYPES}
    for kind, codes in KIND_CODES.items():
        assert set(codes) <= seeded, (kind, codes)


def test_an_installation_that_stores_the_keyboard_as_KEYBOARD_still_works():
    rows = master(("KEYBOARD", "Keyboards"), without=("KEYBD",))
    assert match_type(rows, "KEYBOARD").code == "KEYBOARD"  # type: ignore[union-attr]


def test_a_type_found_by_its_name_when_its_code_is_something_else():
    rows = master(("KB01", "Wireless Keyboard"), without=("KEYBD",))
    assert match_type(rows, "KEYBOARD") is None  # the name is not the kind
    rows = master(("KB01", "Keyboard"), without=("KEYBD",))
    assert match_type(rows, "KEYBOARD").code == "KB01"  # type: ignore[union-attr]


def test_an_exact_code_wins_over_the_alternative_and_over_a_name():
    rows = master(("KEYBOARD", "Keyboards (new)"))
    assert match_type(rows, "KEYBOARD").code == "KEYBOARD"  # type: ignore[union-attr]


def test_two_types_with_the_kind_s_name_are_not_guessed_between():
    rows = master(("KB01", "Keyboard"), ("KB02", "KEYBOARD"), without=("KEYBD",))
    assert match_type(rows, "KEYBOARD") is None


def test_an_inactive_type_is_never_chosen():
    assert match_type(master(inactive=("KEYBD",)), "KEYBOARD") is None
    rows = master(("KB01", "Keyboard"), inactive=("KEYBD",))
    assert match_type(rows, "KEYBOARD").code == "KB01"  # type: ignore[union-attr]


def test_a_kind_without_a_type_in_the_master_list_stays_for_the_reviewer():
    assert match_type(master(without=("KEYBD",)), "KEYBOARD") is None
    assert match_type(master(without=("LAPTOP",)), "LAPTOP") is None


@pytest.mark.parametrize("kind", [None, "", "   ", "KEYBOARDS-AND-MORE", "Switch", "Webcam", "Headset"])
def test_nothing_that_is_not_confidently_a_type_is_chosen(kind):
    assert match_type(master(), kind) is None


def test_a_type_that_only_looks_similar_is_not_chosen():
    only = [_new_asset_type("KEYBCOV", "Keyboard Cover"), _new_asset_type("LAPBATT", "laptop battery")]
    assert match_type(only, "KEYBOARD") is None
    assert match_type(only, "LAPTOP") is None


def test_other_kinds_the_provider_may_name_resolve_by_code_or_name():
    """The optional internal AI provider names the kind in its own words; the same rules apply."""
    rows = master()
    assert match_type(rows, "PRINTER").code == "PRINTER"  # type: ignore[union-attr]
    assert match_type(rows, "Mobile Phone").code == "MOBILE"  # type: ignore[union-attr]
    assert match_type(rows, "laptop").code == "LAPTOP"  # type: ignore[union-attr]


def test_matching_never_changes_the_master_data():
    rows = master()
    before = [(r.code, r.name, r.is_active) for r in rows]
    for kind in EXPECTED:
        match_type(rows, kind)
    assert [(r.code, r.name, r.is_active) for r in rows] == before


def test_the_type_a_person_chose_is_compared_with_the_kind_not_with_its_code():
    rows = {r.code: r for r in master()}
    assert kind_is_type("KEYBOARD", rows["KEYBD"])
    assert kind_is_type("LAPTOP", rows["LAPTOP"])
    assert not kind_is_type("KEYBOARD", rows["MOUSE"])
    assert not kind_is_type("LAPTOP", rows["LAPBATT"])
    assert not kind_is_type(None, rows["MOUSE"])


@pytest.mark.parametrize(
    "description, kind",
    [
        ("Dell Latitude 5450 Laptop", "LAPTOP"),
        ("Lenovo ThinkPad E14", "LAPTOP"),
        ("HP Desktop PC with 24 inch monitor", "DESKTOP"),
        ("Dell P2422H 24 inch Monitor", "MONITOR"),
        ("Logitech M221 Silent Mouse", "MOUSE"),
        ("Logitech K120 Keyboard", "KEYBOARD"),
        ("Zebronics Wired Keyboard", "KEYBOARD"),
        # something said about an accessory further on does not change the item
        ("Dell Latitude 5450 Laptop, 16GB, includes laptop bag", "LAPTOP"),
        ("Dell Latitude 5450 Laptop with Laptop Bag", "LAPTOP"),
        # accessories of a kind are not the kind
        ("Laptop Bag 15.6 inch", None),
        ("Laptop Battery 6 cell", None),
        ("Lenovo ThinkPad E14 Laptop Charger 65W", None),
        ("Laptop Charger 65W for Dell", None),
        ("Docking station for laptop", None),
        ("USB to HDMI adapter for laptop", None),
        ("Dell Monitor Stand", None),
        ("Monitor Arm Single", None),
        ("Monitor Arm for Desktop", None),
        ("Mouse Pad Large", None),
        ("Keyboard Cover", None),
        # a set is neither
        ("Wireless Keyboard and Mouse Combo", None),
        ("Keyboard Mouse Combo", None),
        # not a kind the reader names
        ("TP-Link TL-SG1024D 24-Port Gigabit Switch", None),
        ("Logitech Brio 4K Webcam", None),
    ],
)
def test_the_kind_the_reader_names_for_an_item(description: str, kind: str | None):
    assert _type_code(description) == kind


def test_an_accessory_is_still_an_item_line_only_without_a_type():
    assert _is_product("Laptop Bag 15.6 inch")
    assert _type_code("Laptop Bag 15.6 inch") is None
