"""Golden action envelopes: the shape of every tool response of a scripted journey (task M10-09, decision D-26).

The refactor of the run flow (milestones M12 and later) must not change what a host sees. A golden file keeps, per
tool call, the tool name, the sorted argument names and the *shape* of the response: every object key and, for the
keys in ``VOCABULARY``, the exact value. Anything else (ids, digests, timestamps, paths, prose) is reduced to its
type, so the file is stable between machines and runs while a renamed, removed or added field is a difference.

``compare`` returns the differences as ``path: expected -> found`` lines; an empty list means "same envelopes".
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path

GOLDEN_DIR = Path(__file__).with_name("golden")

# Keys whose value is part of the host-visible vocabulary: a change is a change of behaviour, not of data.
VOCABULARY = frozenset(
    {
        "action",
        "stage",
        "state",
        "current_state",
        "status",
        "code",
        "job_id",
        "target_agent",
        "executed_by",
        "type",
        "schema_version",
        "core_assurance",
        "tool",
    }
)


def shape(value: object, key: str = "") -> object:
    """Reduce a JSON value to its shape; vocabulary keys keep their scalar value."""
    if isinstance(value, Mapping):
        return {str(k): shape(v, str(k)) for k, v in sorted(value.items(), key=lambda item: str(item[0]))}
    if isinstance(value, Sequence) and not isinstance(value, str):
        kinds = sorted({json.dumps(shape(item, key), sort_keys=True) for item in value})
        return [json.loads(kind) for kind in kinds]
    if value is None:
        return "<null>"
    if key in VOCABULARY and isinstance(value, str):
        return value
    return f"<{type(value).__name__}>"


def project_transcript(transcript: Sequence[Mapping[str, object]]) -> list[dict[str, object]]:
    """The golden form of a driver transcript."""
    rows: list[dict[str, object]] = []
    for call in transcript:
        arguments = call.get("arguments")
        rows.append(
            {
                "tool": call["tool"],
                "is_error": bool(call.get("is_error")),
                "argument_names": sorted(arguments) if isinstance(arguments, Mapping) else [],
                "response": shape(call.get("response")),
            }
        )
    return rows


def compare(expected: object, found: object, path: str = "$") -> list[str]:
    """Field-by-field differences between two golden forms."""
    if isinstance(expected, dict) and isinstance(found, dict):
        out = [f"{path}.{key}: expected -> missing" for key in sorted(set(expected) - set(found))]
        out += [f"{path}.{key}: missing -> found" for key in sorted(set(found) - set(expected))]
        for key in sorted(set(expected) & set(found)):
            out += compare(expected[key], found[key], f"{path}.{key}")
        return out
    if isinstance(expected, list) and isinstance(found, list):
        if len(expected) != len(found):
            return [f"{path}: {len(expected)} entries -> {len(found)} entries"]
        return [d for i, (a, b) in enumerate(zip(expected, found)) for d in compare(a, b, f"{path}[{i}]")]
    return [] if expected == found else [f"{path}: {expected!r} -> {found!r}"]


def read_golden(name: str) -> list[dict[str, object]]:
    data: list[dict[str, object]] = json.loads((GOLDEN_DIR / f"{name}.json").read_text(encoding="utf-8"))
    return data


def write_golden(name: str, rows: list[dict[str, object]]) -> None:
    GOLDEN_DIR.mkdir(exist_ok=True)
    text = json.dumps(rows, indent=1, ensure_ascii=False, sort_keys=True) + "\n"
    (GOLDEN_DIR / f"{name}.json").write_text(text, encoding="utf-8", newline="\n")
