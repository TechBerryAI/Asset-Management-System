"""Readable reference numbers used in emails, tickets and the audit trail.

AM-REP-00045 is repair 45, AM-APR-00012 approval 12, and so on. The number is the
record's own id, so it never changes and needs no counter of its own.
"""

from __future__ import annotations

import re

PREFIXES = {
    "repair": "REP",
    "approval": "APR",
    "purchase": "PUR",
    "ticket": "TKT",
    "invoice": "INV",
    "email": "EML",
}
_PATTERN = re.compile(r"\[?(AM-([A-Z]{3})-(\d{5,}))\]?")


def reference_no(kind: str, record_id: int) -> str:
    return f"AM-{PREFIXES[kind]}-{record_id:05d}"


def parse_reference(text: str) -> tuple[str, int] | None:
    """The kind and id named in a subject such as "Re: [AM-REP-00045] Repair request"."""
    match = _PATTERN.search(text or "")
    if not match:
        return None
    by_prefix = {v: k for k, v in PREFIXES.items()}
    kind = by_prefix.get(match.group(2))
    return (kind, int(match.group(3))) if kind else None
