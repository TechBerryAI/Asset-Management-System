import pytest

from app.services.labels import format_asset_type_name


@pytest.mark.unit
def test_format_asset_type_name_title_case_and_acronyms():
    assert format_asset_type_name("HARD DISK") == "Hard Disk"
    assert format_asset_type_name("monitor") == "Monitor"
    assert format_asset_type_name("KEYBOARD") == "Keyboard"
    assert format_asset_type_name("mouse") == "Mouse"
    assert format_asset_type_name("CPU") == "CPU"
    assert format_asset_type_name("RAM") == "RAM"
    assert format_asset_type_name("SSD") == "SSD"
    assert format_asset_type_name("HDMI CABLE TV") == "HDMI Cable TV"
    assert format_asset_type_name("VGA CABLE") == "VGA Cable"
    assert format_asset_type_name("Adapter") == "Adapter"
    assert format_asset_type_name("WIFI ADAPTER USB") == "WIFI Adapter USB"
    assert format_asset_type_name("laptop battery") == "Laptop Battery"
    assert format_asset_type_name("windows 10 pro") == "Windows 10 Pro"
    assert format_asset_type_name("Laptop") == "Laptop"
    assert format_asset_type_name("Desktop") == "Desktop"
    assert format_asset_type_name("PoE Switch") == "PoE Switch"
    assert format_asset_type_name("POE Switch") == "PoE Switch"
    assert format_asset_type_name("poe switch") == "PoE Switch"
