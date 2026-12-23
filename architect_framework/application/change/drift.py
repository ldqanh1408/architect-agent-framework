"""Source drift: the sources now against the digests recorded when the run read them (task M7-01, GJ-6).

The baseline is the Stage 0 source inventory. The comparison scans the workspace again with the same scanner
(no network, no model), so a changed, added or removed source is found by the rules that decided what a source is.
Files the runtime writes itself (the pages of the plan and the generated files of the layout contract) are not sources.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from architect_framework.application.change.generated import GeneratedOutputs, _norm_rel, generated_outputs
from architect_framework.application.kernel.state_repair import read_state_json
from architect_framework.application.stages.stage0_scanner import SourceInventoryScanner
from architect_framework.application.workspace_layout import layout_for


def _digests(files: list[dict[str, Any]], generated: GeneratedOutputs) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in files:
        if not isinstance(item, Mapping) or not item.get("rel_path"):
            continue
        rel = _norm_rel(str(item["rel_path"]))
        if rel not in generated:
            out[rel] = str(item.get("sha256") or "")
    return out


def _baseline_entries(
    inventory: Mapping[str, Any] | None, snapshot: Mapping[str, Any] | None
) -> list[dict[str, Any]] | None:
    if snapshot is not None and isinstance(snapshot.get("sources"), list):
        return list(snapshot["sources"])
    if inventory is not None and isinstance(inventory.get("files"), list):
        return list(inventory["files"])
    return None


def detect_drift(workspace_root: Path | str) -> dict[str, Any]:
    """Changed, added and removed sources, sorted by path; ``NO_BASELINE`` when no Stage 0 baseline exists (S08.4)."""
    root = Path(workspace_root).resolve()
    layout = layout_for(root)
    inventory = read_state_json(layout.path("source_inventory"), "source_inventory")
    snapshot = read_state_json(layout.path("source_snapshot"), "source_snapshot")
    baseline = _baseline_entries(inventory, snapshot)
    if baseline is None:
        return {"status": "NO_BASELINE", "changed": [], "added": [], "removed": []}
    generated = generated_outputs(root)
    before = _digests(baseline, generated)
    after = _digests(SourceInventoryScanner(root).scan()["files"], generated)
    changed = [
        {"path": p, "before": before[p], "after": after[p]}
        for p in sorted(before.keys() & after.keys())
        if before[p] != after[p]
    ]
    added = [{"path": p, "after": after[p]} for p in sorted(after.keys() - before.keys())]
    removed = [{"path": p, "before": before[p]} for p in sorted(before.keys() - after.keys())]
    status = "DRIFT" if changed or added or removed else "NO_DRIFT"
    return {"status": status, "changed": changed, "added": added, "removed": removed}


def drifted_paths(report: Mapping[str, Any]) -> list[str]:
    """Every path a drift report names, sorted."""
    return sorted({_norm_rel(str(item["path"])) for key in ("changed", "added", "removed") for item in report.get(key) or ()})


__all__ = ["detect_drift", "drifted_paths"]
