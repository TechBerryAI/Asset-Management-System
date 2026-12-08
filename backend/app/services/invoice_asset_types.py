"""Which asset type of the master list a kind of item read from an invoice stands for.

The reader recognises a few kinds of item (LAPTOP, DESKTOP, MONITOR, MOUSE, KEYBOARD). The master list of asset types
belongs to the company: its codes are not the reader's words (the keyboard type has the code KEYBD and the name
KEYBOARD) and they differ between installations. A kind is therefore never compared with a code by hand; it is
resolved here, to a type that exists, is active, and is the only one that stands for the kind.

A kind resolves in this order and stops at the first step that finds a type:
1. the type whose code is the kind (LAPTOP -> LAPTOP);
2. a type whose code is one the kind is known to be stored under (KEYBOARD -> KEYBD);
3. the one type whose name is the kind (KEYBOARD, Keyboard, keyboard). If two types have that name nothing is chosen.

When nothing resolves the unit is left without a type and the reviewer chooses it. Nothing is created or renamed.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from app.models.asset import AssetType

# Other codes a kind is stored under in the master list shipped with the application (app/seed.py).
KIND_CODES: dict[str, tuple[str, ...]] = {
    "KEYBOARD": ("KEYBD",),
}


def _plain(text: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", "", (text or "").casefold())


def _codes(kind: str) -> tuple[str, ...]:
    return (kind.strip().upper(), *KIND_CODES.get(kind.strip().upper(), ()))


def match_type(types: Iterable[AssetType], kind: str | None) -> AssetType | None:
    """The one active type that stands for this kind of item, or None when there is not exactly one."""
    if not kind or not kind.strip():
        return None
    active = [t for t in types if t.is_active]
    by_code = {t.code.upper(): t for t in active}
    for code in _codes(kind):
        if code in by_code:
            return by_code[code]
    named = [t for t in active if _plain(t.name) == _plain(kind)]
    return named[0] if len(named) == 1 else None


def kind_is_type(kind: str | None, asset_type: AssetType) -> bool:
    """Whether a kind of item read from a bill is the asset type a person chose (used to compare, never to change)."""
    if not kind or not kind.strip():
        return False
    return asset_type.code.upper() in _codes(kind) or _plain(asset_type.name) == _plain(kind)
