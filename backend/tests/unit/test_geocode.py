"""Address formatting for map popups (no network)."""

from __future__ import annotations

import pytest

from app.services.geocode import format_address


@pytest.mark.unit
def test_format_address_includes_neighbourhood_and_prefers_display_name():
    address = format_address(
        {
            "display_name": (
                "Eastern Express Highway, Vikhroli Gaon, Pirojsha Godrej Nagar, "
                "N Ward, Mumbai Zone 6, Mumbai, Mumbai Suburban District, "
                "Maharashtra, 400079, India"
            ),
            "address": {
                "road": "Eastern Express Highway",
                "neighbourhood": "Vikhroli Gaon",
                "suburb": "Pirojsha Godrej Nagar",
                "city_district": "Mumbai Zone 6",
                "city": "Mumbai",
                "state_district": "Mumbai Suburban District",
                "state": "Maharashtra",
                "postcode": "400079",
                "country": "India",
            },
        }
    )
    assert "Vikhroli Gaon" in address
    assert "Pirojsha Godrej Nagar" in address
    assert "400079" in address


@pytest.mark.unit
def test_format_address_uses_house_number_when_present():
    address = format_address(
        {
            "address": {
                "house_number": "12",
                "road": "Hill Road",
                "suburb": "Bandra",
                "city": "Mumbai",
                "country": "India",
            }
        }
    )
    assert address.startswith("12 Hill Road")


@pytest.mark.unit
def test_format_address_falls_back_to_display_name():
    assert format_address({"display_name": "Godrej Hillside Colony, Mumbai"}) == (
        "Godrej Hillside Colony, Mumbai"
    )


@pytest.mark.unit
def test_format_address_empty_payload():
    assert format_address({}) == "Address unavailable"
