"""Pin the derived catalog to the run identity and detect catalog drift (SPEC_10 S10.7, SPEC_08 S08.1).

A run derives into `.aaf/derived/<digest>/` and records its `catalog_digest` in `RunIndex`.
Subsequent stages read the run's pinned snapshot. `doctor` warns when installed frames differ.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from architect_framework.application import ports as app_ports
from architect_framework.application.run_identity import RunIndex
from architect_framework.application.workspace_layout import layout_for


def pinned_digest(workspace_root: Path | str, run_id: str | None = None) -> str | None:
    """Return the catalog_digest pinned to `run_id`, or the active/latest run in the workspace (S10.7)."""
    layout = layout_for(workspace_root)
    run_index = RunIndex.for_layout(layout)
    if not run_index.path.is_file():
        return None
    target_run_id = run_id
    if target_run_id is None:
        state_file = layout.path("pipeline_state")
        if state_file.is_file():
            try:
                data = json.loads(state_file.read_text(encoding="utf-8"))
                target_run_id = data.get("run_id") if isinstance(data, dict) else None
            except (OSError, ValueError):
                pass
        if not target_run_id:
            runs = run_index.runs()
            if runs:
                target_run_id = runs[-1].get("run_id")
    if not target_run_id:
        return None
    entry = run_index.entry(target_run_id)
    if entry and entry.get("catalog_digest"):
        return str(entry["catalog_digest"])
    return None


def pin_catalog(
    workspace_root: Path | str,
    run_id: str,
    *,
    environ: Any = None,
    home: Path | None = None,
) -> str | None:
    """Derive and pin the catalog digest for `run_id` into RunIndex (S10.7).

    Returns the pinned digest, or None if no FrameCatalog adapter is bound.
    """
    layout = layout_for(workspace_root)
    run_index = RunIndex.for_layout(layout)
    entry = run_index.entry(run_id)
    if entry and entry.get("catalog_digest"):
        return str(entry["catalog_digest"])
    try:
        catalog = app_ports.get_frame_catalog()
    except RuntimeError:
        return None
    derived_root = layout.path("derived_dir")
    derived = catalog.derived(run=None, derived_root=derived_root, environ=environ, home=home)
    # S10.11 / GJ-NEG-10: an unselected rejected leaf does not stop a run, a selected one does (ERR-FRAME-INVALID).
    passport_file = layout.path("project_passport")
    selected: set[str] = set()
    if passport_file.is_file():
        try:
            p_data = json.loads(passport_file.read_text(encoding="utf-8"))
            if not isinstance(p_data, dict):
                raise ValueError("project passport must be a JSON object")
            for s in p_data.get("skills") or []:
                if isinstance(s, dict) and s.get("skill_id"):
                    selected.add(str(s["skill_id"]))
        except (OSError, ValueError) as exc:
            from architect_framework.domain.errors import SchemaError  # noqa: PLC0415

            raise SchemaError(
                "ERR-SCHEMA-VALIDATION-FAILED",
                f"{passport_file}: cannot read project passport: {exc}",
            ) from exc
    manifest = derived.get("manifest") or {}
    rejected = manifest.get("rejected") or []
    if rejected:
        for rej in rejected:
            rej_skill_id = rej.get("skill_id")
            if rej_skill_id and str(rej_skill_id) in selected:
                from architect_framework.domain.errors import SchemaError  # noqa: PLC0415

                path_str = str(rej.get("path") or "")
                raise SchemaError(
                    rej.get("code") or "ERR-FRAME-INVALID",
                    f"{path_str}: {rej.get('reason', 'invalid leaf')}",
                )
    digest = str(derived["catalog_digest"])
    state = entry.get("state", "UNINITIALIZED") if entry else "UNINITIALIZED"
    run_index.upsert(run_id, state=state, catalog_digest=digest)
    return digest


def pinned_catalog(
    workspace_root: Path | str,
    run_id: str | None = None,
    *,
    environ: Any = None,
    home: Path | None = None,
) -> dict[str, Any] | None:
    """Read the run's pinned catalog snapshot from `.aaf/derived/<digest>/` (S10.7)."""
    digest = pinned_digest(workspace_root, run_id)
    if not digest:
        return None
    try:
        catalog = app_ports.get_frame_catalog()
    except RuntimeError:
        return None
    layout = layout_for(workspace_root)
    return catalog.derived(
        run={"catalog_digest": digest},
        derived_root=layout.path("derived_dir"),
        environ=environ,
        home=home,
    )


def leaf_origins(workspace_root: Path | str, run_id: str | None = None) -> dict[str, Any]:
    """Map each leaf key in the pinned catalog to `{root, digest}` (S08.1)."""
    cat = pinned_catalog(workspace_root, run_id)
    if not cat:
        return {}
    manifest = cat.get("manifest") or {}
    origins: dict[str, Any] = {}
    for leaf in manifest.get("leaves", []):
        key = leaf.get("key")
        if not key:
            continue
        digests = leaf.get("descriptor_digests") or {}
        leaf_digest = hashlib.sha256(
            "\n".join(f"{k}:{v}" for k, v in sorted(digests.items())).encode("utf-8")
        ).hexdigest()
        origins[key] = {
            "root": leaf.get("origin_root", ""),
            "digest": leaf_digest,
        }
    return origins


def catalog_drift(
    workspace_root: Path | str,
    run_id: str | None = None,
    *,
    environ: Any = None,
    home: Path | None = None,
) -> dict[str, Any] | None:
    """Check whether installed skill frames have drifted from the pinned catalog (S10.7).

    Returns None if no pinned run exists in the workspace.
    """
    pinned = pinned_digest(workspace_root, run_id)
    if not pinned:
        return None
    try:
        catalog = app_ports.get_frame_catalog()
    except RuntimeError:
        return None
    layout = layout_for(workspace_root)
    derived_root = layout.path("derived_dir")
    current = catalog.derived(run=None, derived_root=derived_root, environ=environ, home=home)
    current_digest = str(current.get("catalog_digest") or "")
    return {
        "pinned_digest": pinned,
        "current_digest": current_digest,
        "drift": bool(pinned != current_digest),
    }


drift = catalog_drift

__all__ = [
    "catalog_drift",
    "drift",
    "leaf_origins",
    "pin_catalog",
    "pinned_catalog",
    "pinned_digest",
]
