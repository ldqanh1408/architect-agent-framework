"""Direct page write run guard for host PreToolUse hooks (SPEC_05 S05.6, SPEC_22 S22.4).

While a run is in Stage 3, Stage 4, or rework, any write-class tool call targeting
``architecture/**`` from a session without an active lease (including the leader's own
session) is denied with policy ``POL-RUN-GUARD`` and the plain S05.6 message. When a
harness descriptor declares marker kind ``none``, the hook cannot distinguish the leader
from a worker, so ``POL-RUN-GUARD`` stays off and the audit layer catches direct writes.
"""

from __future__ import annotations

import json
import math
import ntpath
import os
import re
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from architect_framework.application.kernel.atomic_commit import extended
from architect_framework.interfaces.bootstrap import workspace_layout_for

RUN_GUARD_POLICY = "POL-RUN-GUARD"
RUN_GUARD_STATES = ("STAGE3_WAVE_AUTHORING", "STAGE4_VERIFICATION_AND_JEV")
RUN_GUARD_REASON = "A run is writing these pages. Wait for it, or say *stop*."
RUN_GUARD_RECOVERY = "Wait for the run to finish, or say stop before editing pages directly."
_EXT_UNC = "\\\\?\\UNC\\"
_EXT_LOCAL = "\\\\?\\"
_MAX_COMPONENT_BYTES = 255


def _strip_ext(path: Path | str) -> Path:
    if os.name != "nt":
        return Path(path)
    raw = os.fspath(path)
    if raw[:8].upper() == _EXT_UNC:
        return Path("\\\\" + raw[len(_EXT_UNC) :])
    if raw.startswith(_EXT_LOCAL):
        return Path(raw[len(_EXT_LOCAL) :])
    return Path(path)


def _is_valid_ext_local(raw: str) -> bool:
    return len(raw) >= 7 and raw.startswith(_EXT_LOCAL) and raw[4].isalpha() and raw[5] == ":" and raw[6] in ("\\", "/")


def _validate_target_raw(raw: str) -> str:
    if not isinstance(raw, str) or not raw or raw != raw.strip():
        raise ValueError(f"target path {raw!r} is empty or has surrounding whitespace")
    if "\x00" in raw or "\r" in raw or "\n" in raw:
        raise ValueError(f"target path {raw!r} contains control characters")
    if raw.startswith(("\\\\.\\", "//./", "//?/", "//")) or raw[:8].upper() == _EXT_UNC:
        raise ValueError(f"UNC or device target path {raw!r} cannot be normalized")
    if raw.startswith("\\\\") and not _is_valid_ext_local(raw):
        raise ValueError(f"UNC target path {raw!r} cannot be normalized")
    if raw.startswith(_EXT_LOCAL):
        if os.name != "nt" or not _is_valid_ext_local(raw):
            raise ValueError(f"extended target path {raw!r} cannot be normalized")
        tail_source = raw[len(_EXT_LOCAL) :]
    else:
        tail_source = raw
    drive, tail = ntpath.splitdrive(tail_source.replace("/", "\\"))
    if drive.startswith("\\\\") or (drive and not tail.startswith("\\")) or ":" in tail:
        raise ValueError(f"target path {raw!r} cannot be normalized")
    for part in re.split(r"[\\/]+", tail):
        if len(part.encode("utf-8")) > _MAX_COMPONENT_BYTES:
            raise ValueError(f"target path {raw!r} component exceeds {_MAX_COMPONENT_BYTES} bytes")
    return raw


def _is_link(path: Path) -> bool:
    fs_p = extended(path) if os.name == "nt" else path
    return bool(
        path.is_symlink()
        or getattr(path, "is_junction", lambda: False)()
        or fs_p.is_symlink()
        or getattr(fs_p, "is_junction", lambda: False)()
    )


def _rel_under_workspace(candidate: Path, bases: Sequence[Path]) -> str | None:
    c_parts = candidate.parts
    for base in bases:
        b_parts = base.parts
        if len(c_parts) < len(b_parts):
            continue
        if os.name == "nt":
            match = tuple(p.casefold() for p in c_parts[: len(b_parts)]) == tuple(p.casefold() for p in b_parts)
        else:
            match = c_parts[: len(b_parts)] == b_parts
        if match:
            return "/".join(c_parts[len(b_parts) :]) or "."
    return None


def _has_unresolved_link_under(resolved: Path, resolved_ws: Path) -> bool:
    rel = _rel_under_workspace(resolved, (resolved_ws,))
    if rel is None or rel == ".":
        return _is_link(resolved)
    cur = resolved_ws
    for part in rel.split("/"):
        cur = cur / part
        if _is_link(cur):
            return True
    return False


def guard_targets(payload: Mapping[str, Any], workspace: Path) -> list[str]:
    """Normalized workspace-relative POSIX targets for ``POL-RUN-GUARD`` / ``POL-RUN-STOPPED``.

    Evaluates both lexical and resolved paths (case-insensitively on Windows when comparing
    against the workspace root) so ``..`` segments or Windows disk-case differences targeting
    ``architecture/**`` are never dropped, and fails closed on unnormalizable or unresolvable
    symlink/junction targets.
    """
    from architect_framework.interfaces import hook_scope

    clean_ws = _strip_ext(workspace)
    resolved_ws = _strip_ext(workspace.resolve())
    ws_drive, _ = ntpath.splitdrive(str(clean_ws).replace("/", "\\"))
    results: list[str] = []
    for raw in hook_scope._targets(payload):
        raw_str = _validate_target_raw(raw)
        clean_raw = _strip_ext(raw_str)
        t_drive, _ = ntpath.splitdrive(str(clean_raw).replace("/", "\\"))
        if t_drive and ws_drive and t_drive.upper() != ws_drive.upper():
            continue
        joined = clean_raw if clean_raw.is_absolute() else (clean_ws / clean_raw)
        lexical = _strip_ext(Path(os.path.abspath(joined)))
        try:
            resolved = _strip_ext(joined.resolve())
        except (OSError, RuntimeError) as exc:
            raise ValueError(f"target path {raw!r} cannot be resolved ({type(exc).__name__})") from exc
        if _has_unresolved_link_under(resolved, resolved_ws):
            raise ValueError(f"target path {raw!r} passes through an unresolvable symlink or junction")
        for candidate in (lexical, resolved):
            rel = _rel_under_workspace(candidate, (resolved_ws, clean_ws))
            if rel is not None and rel not in results:
                results.append(rel)
    return results


def output_root_rel(workspace: Path, root: Path) -> str:
    """Return the workspace-relative POSIX path of the architecture output folder."""
    layout = workspace_layout_for(workspace, root)
    return layout.output_root.relative_to(layout.workspace_root).as_posix()


def targets_output_pages(targets: Sequence[str], output_rel: str) -> bool:
    """Return True when any workspace-relative target sits inside ``output_rel``."""
    out = output_rel.lower() if os.name == "nt" else output_rel
    prefix = f"{out}/"
    for rel in targets:
        norm = rel.lower() if os.name == "nt" else rel
        if norm == out or norm.startswith(prefix):
            return True
    return False


def _lease_expires_at(rec: Mapping[str, Any]) -> float:
    raw = rec["expires_at"]
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise ValueError("lease expires_at must be a finite number")
    val = float(raw)
    if not math.isfinite(val):
        raise ValueError("lease expires_at must be finite")
    return val


def has_active_lease(workspace: Path, root: Path, *, explicit_job_id: str = "") -> bool:
    """Read-only check for an active non-expired lease (never acquires the run lock).

    Raises ``ValueError`` when an existing lease store is corrupt or unreadable so the
    caller fails closed with ``POL-HOOK-UNJUDGEABLE``.
    """
    layout = workspace_layout_for(workspace, root)
    store = layout.path("lease_store")
    if not store.exists():
        return False
    try:
        raw = json.loads(store.read_text(encoding="utf-8"))
        leases = raw["leases"]
        if not isinstance(leases, Mapping):
            raise ValueError("leases entry is not a mapping")
        now = time.time()
        live = [
            job_id
            for job_id, rec in leases.items()
            if isinstance(rec, Mapping) and rec.get("status") == "active" and _lease_expires_at(rec) > now
        ]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError(f"lease store cannot be read ({type(exc).__name__})") from exc
    if explicit_job_id:
        return explicit_job_id in live
    return bool(live)


def evaluate_run_guard(
    state_name: str,
    targets: Sequence[str],
    workspace: Path,
    root: Path,
    *,
    marker: str,
    completing: bool,
    worker: bool,
    explicit_job_id: str = "",
) -> dict[str, str] | None:
    """Return a ``POL-RUN-GUARD`` denial dict or ``None`` when the guard does not deny."""
    if completing or marker == "none" or state_name not in RUN_GUARD_STATES:
        return None
    output_rel = output_root_rel(workspace, root)
    if not targets_output_pages(targets, output_rel):
        return None
    if not worker or not has_active_lease(workspace, root, explicit_job_id=explicit_job_id):
        return {
            "policy_id": RUN_GUARD_POLICY,
            "reason": RUN_GUARD_REASON,
            "recovery": RUN_GUARD_RECOVERY,
        }
    return None


__all__ = [
    "RUN_GUARD_POLICY",
    "RUN_GUARD_REASON",
    "RUN_GUARD_RECOVERY",
    "RUN_GUARD_STATES",
    "evaluate_run_guard",
    "guard_targets",
    "has_active_lease",
    "output_root_rel",
    "targets_output_pages",
]
