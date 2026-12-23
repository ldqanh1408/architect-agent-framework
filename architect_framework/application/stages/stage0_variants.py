"""Stage 0 variant extraction and slot expansion (SPEC_10 S10.9, SPEC_03 S03.0).

Extracts variant values per key with evidence anchors from workspace sources.
Expands slot paths containing ``{variant}`` into per-value paths, detects
conflicts (ERR-VARIANT-CONFLICT), and marks unevidenced defaults as assumptions.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from architect_framework.domain.errors import SchemaError
from architect_framework.domain.utils.source_encoding import read_source_file, split_normalized_lines

_ROUTE_VERSION_RE = re.compile(r"/(v[0-9]+)/")
_OPENAPI_VERSION_RE = re.compile(r"""(?:^|\s)version:\s*['"]?([0-9]+)(?:\.[0-9]+)*['"]?""", re.IGNORECASE)
_ENV_CONFIG_RE = re.compile(r"\.(dev|staging|prod)\.", re.IGNORECASE)

_SKIP_DIRS = frozenset({
    ".aaf",
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".venv",
    "venv",
    "dist",
    "build",
})
from architect_framework.application.workspace_layout import default_document_root as _default_document_root  # noqa: E402
_SKIP_DIRS = _SKIP_DIRS | {_default_document_root()}


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _is_skipped(p: Path, root: Path) -> bool:
    try:
        rel = p.relative_to(root)
    except ValueError:
        return False
    return any(part in _SKIP_DIRS for part in rel.parts)


def _workspace_files(root: Path) -> list[Path]:
    if not root.is_dir():
        return []
    files: list[Path] = []
    for p in root.rglob("*"):
        if p.is_file() and not _is_skipped(p, root):
            files.append(p)
    return sorted(files)


def _make_anchor(rel_path: str, start: int, end: int, digest: str) -> dict[str, Any]:
    return {
        "file": rel_path.replace("\\", "/"),
        "line_start": start,
        "line_end": end,
        "sha256": digest,
    }


def _read_decoded_text(path: Path) -> str | None:
    decoded = read_source_file(path)
    if not decoded.ok or decoded.text is None:
        return None
    return decoded.text


def _extract_version_routes(root: Path, files: list[Path]) -> dict[str, list[dict[str, Any]]]:
    evidence: dict[str, list[dict[str, Any]]] = {}
    for p in files:
        if p.suffix in (".py", ".js", ".ts", ".go", ".java", ".rs", ".rb", ".php", ".cs"):
            try:
                content = _read_decoded_text(p)
            except OSError:
                continue
            if content is None:
                continue
            lines = split_normalized_lines(content)
            rel = str(p.relative_to(root))
            for idx, line in enumerate(lines, 1):
                match = _ROUTE_VERSION_RE.search(line)
                if match:
                    val = match.group(1).lower()
                    anchor = _make_anchor(rel, idx, idx, _sha256_text(line))
                    evidence.setdefault(val, []).append(anchor)
    return evidence


def _extract_version_openapi(root: Path, files: list[Path]) -> dict[str, list[dict[str, Any]]]:
    evidence: dict[str, list[dict[str, Any]]] = {}
    for p in files:
        name_lower = p.name.lower()
        if "openapi" in name_lower or "asyncapi" in name_lower or p.suffix in (".yaml", ".yml", ".json"):
            try:
                content = _read_decoded_text(p)
            except OSError:
                continue
            if content is None or not ("openapi" in content or "asyncapi" in content or "paths:" in content):
                continue
            rel = str(p.relative_to(root))
            lines = split_normalized_lines(content)
            for idx, line in enumerate(lines, 1):
                m = _OPENAPI_VERSION_RE.search(line)
                if m:
                    major = m.group(1)
                    val = f"v{major}"
                    anchor = _make_anchor(rel, idx, idx, _sha256_text(line))
                    evidence.setdefault(val, []).append(anchor)
    return evidence


def _extract_version_folders(root: Path) -> dict[str, list[dict[str, Any]]]:
    evidence: dict[str, list[dict[str, Any]]] = {}
    if not root.is_dir():
        return evidence
    for p in root.rglob("*"):
        if p.is_dir() and not _is_skipped(p, root):
            if re.match(r"^v[0-9]+$", p.name, re.IGNORECASE):
                val = p.name.lower()
                rel = str(p.relative_to(root))
                anchor = _make_anchor(rel, 1, 1, "")
                evidence.setdefault(val, []).append(anchor)
    return evidence


def extract_version_variants(root: Path, files: list[Path] | None = None) -> dict[str, list[dict[str, Any]]]:
    """Extract API/version variant values (e.g. 'v1', 'v2') with evidence anchors (S10.9)."""
    src_files = files if files is not None else _workspace_files(root)
    routes = _extract_version_routes(root, src_files)
    openapi = _extract_version_openapi(root, src_files)
    folders = _extract_version_folders(root)

    merged: dict[str, list[dict[str, Any]]] = {}
    for source in (routes, openapi, folders):
        for val, anchors in source.items():
            merged.setdefault(val, []).extend(anchors)
    return merged


def _extract_env_configs(root: Path, files: list[Path]) -> dict[str, list[dict[str, Any]]]:
    evidence: dict[str, list[dict[str, Any]]] = {}
    for p in files:
        m = _ENV_CONFIG_RE.search(p.name)
        if m:
            val = m.group(1).lower()
            rel = str(p.relative_to(root))
            try:
                content = _read_decoded_text(p)
                if content is None:
                    continue
                first_line = split_normalized_lines(content)[:1]
                digest = _sha256_text(first_line[0]) if first_line else ""
            except OSError:
                digest = ""
            anchor = _make_anchor(rel, 1, 1, digest)
            evidence.setdefault(val, []).append(anchor)
    return evidence


def _extract_env_folders(root: Path) -> dict[str, list[dict[str, Any]]]:
    evidence: dict[str, list[dict[str, Any]]] = {}
    env_dir = root / "environments"
    if env_dir.is_dir():
        for sub in env_dir.iterdir():
            if sub.is_dir() and not sub.name.startswith("."):
                val = sub.name.lower()
                rel = str(sub.relative_to(root))
                anchor = _make_anchor(rel, 1, 1, "")
                evidence.setdefault(val, []).append(anchor)
    return evidence


def extract_environment_variants(root: Path, files: list[Path] | None = None) -> dict[str, list[dict[str, Any]]]:
    """Extract environment variant values (e.g. 'dev', 'staging', 'prod') with evidence anchors (S10.9)."""
    src_files = files if files is not None else _workspace_files(root)
    configs = _extract_env_configs(root, src_files)
    folders = _extract_env_folders(root)

    merged: dict[str, list[dict[str, Any]]] = {}
    for source in (configs, folders):
        for val, anchors in source.items():
            merged.setdefault(val, []).extend(anchors)
    return merged


_EXTRACTORS: dict[str, Callable[[Path, list[Path] | None], dict[str, list[dict[str, Any]]]]] = {
    "version": extract_version_variants,
    "environment": extract_environment_variants,
}


def extract_variants(
    workspace_root: Path | str,
    variant_key: str,
    default: str | None = None,
    files: list[Path] | None = None,
) -> dict[str, Any]:
    """Extract variant values and evidence anchors for one variant_key (S10.9)."""
    root = Path(workspace_root).resolve()
    extractor = _EXTRACTORS.get(variant_key)
    if extractor is None:
        # SPEC_10 S10.9: an unknown key uses only variant_default
        if default:
            return {
                "key": variant_key,
                "values": [default],
                "evidence": {},
                "assumption": True,
                "default": default,
            }
        return {
            "key": variant_key,
            "values": [],
            "evidence": {},
            "assumption": False,
            "default": None,
        }

    evidence = extractor(root, files)
    if evidence:
        values = sorted(evidence.keys())
        return {
            "key": variant_key,
            "values": values,
            "evidence": evidence,
            "assumption": False,
            "default": default,
        }
    if default:
        return {
            "key": variant_key,
            "values": [default],
            "evidence": {},
            "assumption": True,
            "default": default,
        }
    return {
        "key": variant_key,
        "values": [],
        "evidence": {},
        "assumption": False,
        "default": None,
    }


def extract_variants_for_slots(
    workspace_root: Path | str,
    slots: Sequence[Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Extract variants for every distinct variant_key declared by the given slots."""
    root = Path(workspace_root).resolve()
    src_files = _workspace_files(root)
    results: dict[str, dict[str, Any]] = {}
    for slot in slots:
        key = slot.get("variant_key")
        if key and key not in results:
            default = slot.get("variant_default")
            results[str(key)] = extract_variants(root, str(key), default=str(default) if default else None, files=src_files)
    return results


def expand_variant_slots(
    slots: Sequence[Mapping[str, Any]],
    variants_map: Mapping[str, Any] | None = None,
    workspace_root: Path | str | None = None,
) -> list[dict[str, Any]]:
    """Expand slot paths containing ``{variant}`` into per-value sibling paths.

    Raises ``SchemaError("ERR-VARIANT-CONFLICT", ...)`` when two slots expand to the same path.
    """
    vmap: dict[str, Any] = dict(variants_map or {})
    if workspace_root is not None:
        root_extracted = extract_variants_for_slots(workspace_root, slots)
        for k, v in root_extracted.items():
            vmap.setdefault(k, v)

    expanded_slots: list[dict[str, Any]] = []
    seen_paths: dict[str, str] = {}

    for slot in slots:
        raw_path = str(slot.get("path", ""))
        slot_id = str(slot.get("id") or raw_path)
        if "{variant}" not in raw_path:
            norm_path = raw_path.replace("\\", "/")
            if norm_path in seen_paths:
                raise SchemaError(
                    "ERR-VARIANT-CONFLICT",
                    f"Two slots expand to the same path {norm_path!r}: {seen_paths[norm_path]!r} and {slot_id!r}.",
                )
            seen_paths[norm_path] = slot_id
            expanded_slots.append(dict(slot))
            continue

        key = str(slot.get("variant_key") or "")
        default = slot.get("variant_default")
        rec = vmap.get(key)
        if rec and rec.get("values"):
            values = list(rec["values"])
            is_assumption = rec.get("assumption", False)
        elif default:
            values = [str(default)]
            is_assumption = True
        else:
            values = []
            is_assumption = False

        if not values and default:
            values = [str(default)]
            is_assumption = True

        for val in values:
            exp_path = raw_path.replace("{variant}", str(val)).replace("\\", "/")
            if exp_path in seen_paths:
                raise SchemaError(
                    "ERR-VARIANT-CONFLICT",
                    f"Two slots expand to the same path {exp_path!r}: {seen_paths[exp_path]!r} and {slot_id!r}.",
                )
            seen_paths[exp_path] = slot_id

            new_slot = dict(slot)
            new_slot["path"] = exp_path
            new_slot["variant"] = val
            new_slot["variant_key"] = key
            if "id" in slot:
                new_slot["id"] = f"{slot['id']}-{str(val).upper().replace('-', '_')}"
            if is_assumption:
                new_slot["assumption"] = True
            expanded_slots.append(new_slot)

    return expanded_slots


__all__ = [
    "expand_variant_slots",
    "extract_environment_variants",
    "extract_variants",
    "extract_variants_for_slots",
    "extract_version_variants",
]
