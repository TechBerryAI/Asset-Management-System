"""Reverse geocoding for agent map popups (OpenStreetMap Nominatim)."""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Any

import httpx

logger = logging.getLogger(__name__)

_NOMINATIM = "https://nominatim.openstreetmap.org/reverse"
_USER_AGENT = "AssetManagementSystem/1.0 (agent-tracking; internal)"
_CACHE: dict[str, tuple[float, "GeocodeResult"]] = {}
_CACHE_TTL_SECONDS = 60 * 60 * 6
_LOCK = threading.Lock()
_LAST_REQUEST_AT = 0.0
_MIN_INTERVAL_SECONDS = 1.05  # Nominatim polite-use: max ~1 request/second


@dataclass(frozen=True)
class GeocodeResult:
    address: str
    lat: float
    lng: float
    place_name: str | None = None
    maps_url: str = ""


def _cache_key(lat: float, lng: float) -> str:
    # ~1.1 m precision so small location moves get a fresh lookup.
    return f"{lat:.5f},{lng:.5f}"


def _maps_url(lat: float, lng: float) -> str:
    return f"https://www.openstreetmap.org/?mlat={lat:.7f}&mlon={lng:.7f}#map=19/{lat:.7f}/{lng:.7f}"


def format_address(payload: dict[str, Any]) -> str:
    """Build the most precise readable address from a Nominatim reverse payload."""
    parts = payload.get("address") if isinstance(payload.get("address"), dict) else {}
    named = payload.get("namedetails") if isinstance(payload.get("namedetails"), dict) else {}
    place_name = (
        (payload.get("name") or "").strip()
        or (named.get("name") or "").strip()
        or (parts.get("building") or "").strip()
        or (parts.get("amenity") or "").strip()
        or (parts.get("office") or "").strip()
        or (parts.get("shop") or "").strip()
    )

    house = (parts.get("house_number") or parts.get("house_name") or "").strip()
    road = (
        parts.get("road")
        or parts.get("pedestrian")
        or parts.get("footway")
        or parts.get("path")
        or parts.get("residential")
    )
    neighbourhood = parts.get("neighbourhood") or parts.get("quarter") or parts.get("allotments")
    suburb = parts.get("suburb") or parts.get("city_district") or parts.get("borough")
    locality = parts.get("village") or parts.get("town") or parts.get("city") or parts.get("municipality")
    district = parts.get("state_district") or parts.get("county")
    state = parts.get("state")
    postcode = parts.get("postcode")
    country = parts.get("country")

    chunks: list[str] = []

    def add(value: object | None) -> None:
        text = str(value).strip() if value is not None else ""
        if text and text not in chunks:
            chunks.append(text)

    add(place_name)
    if house and road:
        add(f"{house} {road}")
    elif house:
        add(house)
    else:
        add(road)
    add(neighbourhood)
    add(suburb)
    add(locality)
    add(district)
    add(state)
    add(postcode)
    add(country)

    assembled = ", ".join(chunks)
    display = (payload.get("display_name") or "").strip()

    # Prefer the longer/more-specific of assembled vs Nominatim display_name.
    if display and (not assembled or display.count(",") >= assembled.count(",")):
        return display
    return assembled or display or "Address unavailable"


def reverse_geocode(lat: float, lng: float) -> GeocodeResult:
    """Return the best available address for coordinates (cached)."""
    maps = _maps_url(lat, lng)
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        return GeocodeResult(address="Invalid coordinates", lat=lat, lng=lng, maps_url=maps)
    if abs(lat) < 0.0001 and abs(lng) < 0.0001:
        return GeocodeResult(address="Address unavailable", lat=lat, lng=lng, maps_url=maps)

    key = _cache_key(lat, lng)
    now = time.monotonic()
    cached = _CACHE.get(key)
    if cached and now - cached[0] < _CACHE_TTL_SECONDS:
        return cached[1]

    global _LAST_REQUEST_AT
    with _LOCK:
        cached = _CACHE.get(key)
        if cached and time.monotonic() - cached[0] < _CACHE_TTL_SECONDS:
            return cached[1]
        wait = _MIN_INTERVAL_SECONDS - (time.monotonic() - _LAST_REQUEST_AT)
        if wait > 0:
            time.sleep(wait)
        try:
            with httpx.Client(timeout=8.0) as client:
                response = client.get(
                    _NOMINATIM,
                    params={
                        "lat": f"{lat:.7f}",
                        "lon": f"{lng:.7f}",
                        "format": "jsonv2",
                        "addressdetails": 1,
                        "namedetails": 1,
                        "extratags": 1,
                        "zoom": 18,
                    },
                    headers={
                        "User-Agent": _USER_AGENT,
                        "Accept": "application/json",
                    },
                )
            _LAST_REQUEST_AT = time.monotonic()
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict) or payload.get("error"):
                result = GeocodeResult(address="Address unavailable", lat=lat, lng=lng, maps_url=maps)
            else:
                place = (payload.get("name") or "").strip() or None
                result = GeocodeResult(
                    address=format_address(payload) or "Address unavailable",
                    lat=lat,
                    lng=lng,
                    place_name=place,
                    maps_url=maps,
                )
        except Exception:
            logger.exception("Reverse geocode failed for %s,%s", lat, lng)
            result = GeocodeResult(address="Address unavailable", lat=lat, lng=lng, maps_url=maps)

        _CACHE[key] = (time.monotonic(), result)
        return result
