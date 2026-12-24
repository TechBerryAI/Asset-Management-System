from app.services.locations import preferred_location


def test_retired_location_names_map_to_the_remaining_site():
    assert preferred_location("Mahape") == "Mahape-Onsite"
    assert preferred_location("Mahape ") == "Mahape-Onsite"
    assert preferred_location("TECHBERRY") == "Techberry OFFICE"
    assert preferred_location("Techberry Infotech") == "Techberry OFFICE"
    assert preferred_location("Techberry office") == "Techberry OFFICE"
    assert preferred_location("Techberry") == "Techberry OFFICE"
    assert preferred_location("Techberry Office") == "Techberry OFFICE"
    assert preferred_location("Techberry OFFICE/CLIENT") == "Techberry OFFICE/CLIENT"
    assert preferred_location("Mahape-Onsite") == "Mahape-Onsite"
