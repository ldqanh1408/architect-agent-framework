"""Write-scope validation and workspace snapshot boundary helpers for Stage 3 envelopes (S05.1)."""

from __future__ import annotations

import ntpath
import os
from pathlib import Path, PurePosixPath
from typing import Any, Mapping, Sequence

from architect_framework.application.kernel.atomic_commit import extended
from architect_framework.application.kernel.path_guard import PathGuard
from architect_framework.application.stages.stage3_pointer_prompt import safe_job_name
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import SecurityError


def validate_envelope_scope(scope: Any) -> None:
    """Validate one declared write scope in a task envelope; fail closed on wildcards or directory-wide roots."""
    if not isinstance(scope, str):
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Invalid write scope in task envelope: {scope!r}")
    if any(ch in scope for ch in "*?[]"):
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Wildcard scope forbidden in task envelope: {scope!r}")
    cleaned = scope.strip().replace("\\", "/")
    if not cleaned or "\x00" in cleaned or cleaned.startswith("/"):
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Invalid write scope in task envelope: {scope!r}")
    if ntpath.splitdrive(cleaned)[0] or os.path.splitdrive(cleaned)[0] or Path(cleaned).is_absolute() or ":" in cleaned:
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Absolute or drive scope forbidden in task envelope: {scope!r}")
    trimmed = cleaned.rstrip("/")
    if not trimmed or any(part in ("", ".", "..") for part in trimmed.split("/")):
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Traversal or empty segment forbidden in task envelope: {scope!r}")
    layout = layout_for(Path("."))
    jobs_dir_prefix = layout.rel("jobs_dir") + "/"
    from architect_framework.application.workspace_layout import default_document_root  # noqa: PLC0415

    artifact_roots = {r.lower() for r in layout.artifact_roots}
    if trimmed.lower() == default_document_root().lower() or trimmed.lower() in artifact_roots:
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Directory-wide scope forbidden in task envelope: {scope!r}")
    if cleaned.lower().startswith(jobs_dir_prefix.lower()):
        remainder = trimmed[len(jobs_dir_prefix) :]
        if not remainder or (cleaned.endswith("/") and "/" in remainder):
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Invalid job directory scope in task envelope: {scope!r}")
        return
    validate_wave_target(cleaned)


def snapshot(root: Path | str, ignore: Sequence[str]) -> dict[str, tuple[int, int]]:
    """Size and mtime of every file or directory link under ``root`` except the ``ignore`` entries."""
    base = Path(root).resolve()
    walk_base = extended(base)
    ignore_set = {str(item).strip("/").replace("\\", "/") for item in ignore if item}
    seen: dict[str, tuple[int, int]] = {}
    for folder, dirs, files in os.walk(walk_base):
        rel_folder = Path(folder).relative_to(walk_base).as_posix()
        kept_dirs: list[str] = []
        for d in dirs:
            rel_dir = d if rel_folder == "." else f"{rel_folder}/{d}"
            if rel_dir in ignore_set:
                continue
            dir_path = Path(folder) / d
            if dir_path.is_symlink() or getattr(dir_path, "is_junction", lambda: False)():
                stat = dir_path.lstat()
                seen[rel_dir] = (stat.st_size, stat.st_mtime_ns)
                continue
            kept_dirs.append(d)
        dirs[:] = kept_dirs
        for name in files:
            path = Path(folder) / name
            rel = path.relative_to(walk_base).as_posix()
            if rel in ignore_set:
                continue
            stat = path.lstat()
            seen[rel] = (stat.st_size, stat.st_mtime_ns)
    return seen


def out_of_scope(
    root: Path | str, before: Mapping[str, tuple[int, int]], scopes: Sequence[str], ignore: Sequence[str]
) -> list[str]:
    """Files created, changed or deleted since ``before`` that no declared write scope covers."""
    after = snapshot(root, ignore)
    changed = sorted(p for p in set(before) | set(after) if before.get(p) != after.get(p))
    violations: list[str] = []
    for rel in changed:
        try:
            PathGuard.assert_write_scope(Path(root) / rel, list(scopes), root)
        except SecurityError:
            violations.append(rel)
    return violations


def _declared_target_paths(job: Mapping[str, Any]) -> tuple[bool, list[Any]]:
    if "target_paths" in job and job["target_paths"] is not None:
        raw = job["target_paths"]
        if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Invalid wave target_paths: {raw!r}")
        return True, list(raw)
    if job.get("target_path") is not None and job.get("target_path") != "":
        return True, [job["target_path"]]
    job_input = job.get("input")
    if isinstance(job_input, Mapping):
        for key in ("target_paths", "pages"):
            if key in job_input and job_input[key] is not None:
                val = job_input[key]
                if isinstance(val, Mapping):
                    return True, sorted(val, key=str)
                if isinstance(val, Sequence) and not isinstance(val, (str, bytes)):
                    return True, list(val)
                raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Invalid wave input.{key}: {val!r}")
    return False, []


def collect_target_paths(job: Mapping[str, Any]) -> list[str]:
    """Return declared string target paths from ``job``."""
    _, targets = _declared_target_paths(job)
    return [str(p) for p in targets]


def validate_wave_target(path: str, *, workspace_root: Path | str | None = None) -> str:
    """Validate an exact Stage 3 wave target page path; fail closed on wildcards or traversal (SPEC_05 S05.1)."""
    if not isinstance(path, str):
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Invalid wave target path: {path!r}")
    cleaned = path.strip().replace("\\", "/")
    if not cleaned or "\x00" in cleaned or cleaned.startswith("/") or cleaned.endswith("/"):
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Invalid wave target path: {path!r}")
    if ntpath.splitdrive(cleaned)[0] or os.path.splitdrive(cleaned)[0] or Path(cleaned).is_absolute() or ":" in cleaned:
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Absolute or drive wave target path forbidden: {path!r}")
    parts = cleaned.split("/")
    if any(part in ("", ".", "..") for part in parts) or "." in Path(cleaned).parts or ".." in Path(cleaned).parts:
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Wildcard or traversal forbidden in wave scope: {path!r}")
    if any(ch in cleaned for ch in "*?[]"):
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Wildcard or traversal forbidden in wave scope: {path!r}")
    layout = layout_for(workspace_root if workspace_root is not None else Path("."))
    protected_roots = {layout.root_name.lower()}
    legacy_root = str(layout.spec.get("legacy_archive_root") or "")
    if legacy_root:
        protected_roots.add(legacy_root.lower())
    if parts[0].lower() in protected_roots:
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Control path forbidden in wave scope: {path!r}")
    artifact_roots = {r.lower() for r in layout.artifact_roots}
    if cleaned.lower() in artifact_roots or PurePosixPath(cleaned).suffix in ("", "."):
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Directory-wide or non-file wave scope forbidden: {path!r}")
    if workspace_root is not None and (Path(workspace_root) / cleaned).is_dir():
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Directory target forbidden in wave scope: {path!r}")
    return cleaned


def wave_write_scopes(
    workspace_root: Path | str,
    job_id: str,
    target_paths: Sequence[str],
    *,
    include_job_dir: bool = False,
) -> list[str]:
    """Exact write scopes for a wave job: target page paths + ``{job_file}`` (SPEC_05 S05.1)."""
    layout = layout_for(workspace_root)
    scopes: list[str] = []
    for raw in target_paths:
        exact = validate_wave_target(raw, workspace_root=workspace_root)
        if exact not in scopes:
            scopes.append(exact)
    job_file = layout.rel("job_file", name=safe_job_name(job_id))
    if job_file not in scopes:
        scopes.append(job_file)
    if include_job_dir:
        job_dir = f"{layout.rel('jobs_dir')}/{job_id}/"
        if job_dir not in scopes:
            scopes.append(job_dir)
    return scopes


def resolve_job_write_scopes(workspace_root: Path | str, job: Mapping[str, Any]) -> list[str]:
    """Return validated write scopes for ``job``; wave jobs get exact target paths + ``{job_file}`` only (S05.1)."""
    job_id = str(job["job_id"])
    kind = str(job.get("kind") or job_id.partition(":")[0].partition("--")[0] or "job")
    raw_field = job.get("write_scopes")
    if raw_field is None:
        raw_scopes: Sequence[Any] = ()
    elif isinstance(raw_field, Sequence) and not isinstance(raw_field, (str, bytes)):
        raw_scopes = raw_field
    else:
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Invalid write_scopes for job {job_id!r}: {raw_field!r}")
    if kind != "wave":
        return [str(s) for s in raw_scopes]
    declared, raw_targets = _declared_target_paths(job)
    targets = [validate_wave_target(t, workspace_root=workspace_root) for t in raw_targets]
    layout = layout_for(workspace_root)
    job_file = layout.rel("job_file", name=safe_job_name(job_id))
    job_dir = f"{layout.rel('jobs_dir')}/{job_id}/"
    target_set = set(targets)
    include_job_dir = False
    explicit_pages: list[str] = []
    for scope in raw_scopes:
        if not isinstance(scope, str):
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Invalid wave write scope: {scope!r}")
        cleaned = scope.strip().replace("\\", "/")
        if cleaned == job_file:
            continue
        if cleaned == job_dir:
            include_job_dir = True
            continue
        exact = validate_wave_target(cleaned, workspace_root=workspace_root)
        if (declared or target_set) and exact not in target_set:
            raise SecurityError(
                "ERR-UNAUTHORIZED-WRITE",
                f"Wave write scope {exact!r} is outside declared target_paths {targets}",
            )
        explicit_pages.append(exact)
    return wave_write_scopes(
        workspace_root,
        job_id,
        targets if declared else explicit_pages,
        include_job_dir=include_job_dir,
    )


__all__ = [
    "collect_target_paths",
    "out_of_scope",
    "resolve_job_write_scopes",
    "snapshot",
    "validate_envelope_scope",
    "validate_wave_target",
    "wave_write_scopes",
]
