"""Stage 1 context assignment: which source units stand behind a bounded context, and the anchor of each match.

A unit joins a context when the context name (case, plural and snake/camel/kebab normalised) matches the unit path,
its heading, the name of a parsed structure item (entity, table, endpoint path segment, state set) or a whole word of
its text. The anchor of each match is recorded so the assignment can be audited; a unit may join several contexts and a
name found nowhere assigns nothing.
"""

from __future__ import annotations

import re
from typing import Any

_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_SPLIT = re.compile(r"[^A-Za-z0-9]+")


def _stem(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def normalise(text: str) -> str:
    """Lower-case stemmed words of ``text`` joined by single spaces and padded, so a name matches only as whole words."""
    words = [w.lower() for part in _SPLIT.split(_CAMEL.sub(" ", text)) for w in part.split() if w]
    return " " + " ".join(_stem(w) for w in words) + " "


def _contains(haystack: str, needle: str) -> bool:
    return bool(needle.strip()) and needle in haystack


def unit_matches(ctx: str, unit: Any) -> list[dict[str, str]]:
    """The anchors (path, heading, structure item, text) at which ``ctx`` is found in ``unit``; empty when nowhere."""
    needle = normalise(ctx)
    found: list[dict[str, str]] = []
    if _contains(normalise(unit.source_path), needle):
        found.append({"anchor": "path", "value": unit.source_path})
    if _contains(normalise(unit.heading), needle):
        found.append({"anchor": "heading", "value": unit.heading})
    for item in unit.structure:
        if _contains(normalise(str(item["name"])), needle):
            found.append({"anchor": f"structure:{item['kind']}", "value": str(item["name"])})
    if _contains(normalise(unit.content), needle):
        found.append({"anchor": "text", "value": ctx})
    return found


def assign_units(ctx: str, source_units: list[Any]) -> tuple[list[Any], dict[str, list[dict[str, str]]]]:
    """Units standing behind ``ctx`` in source order, and per unit id the reasons it was assigned."""
    units: list[Any] = []
    reasons: dict[str, list[dict[str, str]]] = {}
    for u in source_units:
        why = unit_matches(ctx, u)
        if why:
            units.append(u)
            reasons[u.unit_id] = why
    return units, reasons


__all__ = ["assign_units", "normalise", "unit_matches"]
