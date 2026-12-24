"""Display labels for inventory values."""

from __future__ import annotations

import re

# Mixed-case names that title case would otherwise flatten.
DISPLAY_WORDS = {
    "POE": "PoE",
}

# Kept fully uppercase when they appear as a whole word.
ACRONYMS = {
    "AC",
    "CPU",
    "DC",
    "DDR",
    "DDR3",
    "DDR4",
    "DDR5",
    "DVD",
    "GPU",
    "HDD",
    "HDMI",
    "IPS",
    "JIO",
    "LAN",
    "LCD",
    "LED",
    "NVME",
    "OLED",
    "OS",
    "PCIE",
    "PP",
    "PSU",
    "R45",
    "RAM",
    "RJ45",
    "SATA",
    "SSD",
    "TP",
    "TV",
    "USB",
    "VGA",
    "WAN",
    "WIFI",
}

_TOKEN = re.compile(r"[A-Za-z0-9]+|[^A-Za-z0-9]+")


def _format_word(word: str) -> str:
    display = DISPLAY_WORDS.get(word.upper())
    if display:
        return display
    if word.upper() in ACRONYMS:
        return word.upper()
    if word.isdigit():
        return word
    if len(word) >= 2 and word[-1].upper() == "V" and word[:-1].isdigit():
        return f"{word[:-1]}V"
    return word[:1].upper() + word[1:].lower()


def is_other_asset_type(*, code: str | None = None, name: str | None = None) -> bool:
    """True for the catch-all Other type used only on the add-asset form."""
    if (code or "").strip().upper() == "OTHER":
        return True
    return (name or "").strip().lower() == "other"


def format_asset_type_name(name: str | None) -> str:
    """Title-case a type name, keeping known acronyms in full capitals."""
    if not name:
        return ""
    parts: list[str] = []
    for token in _TOKEN.findall(name.strip()):
        if token.isalnum():
            parts.append(_format_word(token))
        else:
            parts.append(token)
    return "".join(parts).strip()
