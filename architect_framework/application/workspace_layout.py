"""The one authority for paths under the workspace control directory (decision D-14, task M1-08).

Paths come from ``contracts/workspace-layout.yml``. Code asks for a name (``layout.rel("source_inventory")``);
no other module spells a control-directory path. This module also keeps the project's ``.gitignore`` in step
(decision D-18): the control directory is never committed by accident.
"""

from __future__ import annotations

import functools
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Mapping

from architect_framework.application import ports as app_ports
from architect_framework.domain.utils.aaf_dir import ensure_aaf_dir

_NO_GIT = "skipped_not_a_git_repository"


class WorkspaceLayout:
    def __init__(self, workspace_root: Path | str, spec: Mapping[str, Any]) -> None:
        self.workspace_root = Path(workspace_root).resolve()
        self.spec = spec
        self.root_name = str(spec["aaf_root"])
        self.aaf_dir = self.workspace_root / self.root_name
        self.legacy_archive_dir = self.workspace_root / str(spec["legacy_archive_root"])
        self.document_roots = tuple(str(root) for root in spec["document_roots"])
        self.artifact_roots = tuple(str(root).strip("/") for root in spec.get("artifact_roots") or ())
        self.redaction_marker = str(spec["redaction_marker"])

    @property
    def output_root(self) -> Path:
        """Primary architecture output root under the workspace (distinct from source root)."""
        return self.workspace_root / self.document_roots[0]

    def is_excluded_source_path(self, raw_path: str | Path) -> bool:
        """Return True when ``raw_path`` targets the control folder or an artifact output root (S03.0)."""
        excluded = {self.root_name, str(self.spec.get("legacy_archive_root") or ""), *self.artifact_roots} - {""}
        raw_str = str(raw_path).strip().replace("\\", "/")
        if not raw_str:
            return False
        candidate = Path(raw_str)
        resolved = candidate.resolve() if candidate.is_absolute() else (self.workspace_root / candidate).resolve()
        try:
            parts = resolved.relative_to(self.workspace_root).parts
        except ValueError:
            return self.root_name in resolved.parts
        return bool(parts and parts[0] in excluded)

    def default_sources(self) -> list[str]:
        """Return sorted top-level workspace entries excluding control, dot-dir, and artifact roots (S03.0)."""
        if not self.workspace_root.is_dir():
            return []
        return [
            entry.name
            for entry in sorted(self.workspace_root.iterdir(), key=lambda p: p.name)
            if not self.is_excluded_source_path(entry) and not (entry.is_dir() and entry.name.startswith("."))
        ]

    def filter_sources(self, sources: Sequence[str | Path] | None) -> list[str] | None:
        """Filter ``.aaf/`` and ``architecture/`` (artifact roots) out of an explicit source list (S03.0)."""
        if sources is None:
            return None
        filtered: list[str] = []
        for src in sources:
            raw_str = str(src).strip().replace("\\", "/")
            if not raw_str:
                continue
            candidate = Path(raw_str)
            resolved = candidate.resolve() if candidate.is_absolute() else (self.workspace_root / candidate).resolve()
            if resolved == self.workspace_root:
                filtered.extend(self.default_sources())
            elif not self.is_excluded_source_path(src):
                filtered.append(str(src))
        return list(dict.fromkeys(filtered))

    def effective_sources(self, sources: Sequence[str | Path] | None) -> list[str] | None:
        """Resolve effective source paths for Stage 0, expanding defaults without excluded roots (S03.0)."""
        if sources is not None:
            return self.filter_sources(sources)
        defaults = self.default_sources()
        if defaults:
            return defaults
        if any((self.workspace_root / root).exists() for root in self.artifact_roots):
            return []
        return None

    def rel(self, key: str, /, **fields: str) -> str:
        """Workspace-relative POSIX path of ``key`` (``{field}`` placeholders filled from ``fields``)."""
        try:
            tail = str(self.spec["paths"][key])
        except KeyError as exc:
            raise KeyError(f"{key!r} is not a path of contracts/workspace-layout.yml") from exc
        return f"{self.root_name}/{tail.format(**fields)}"

    def path(self, key: str, /, **fields: str) -> Path:
        return self.workspace_root / self.rel(key, **fields)

    @property
    def ignore_entry(self) -> str:
        return str(self.spec["ignore_entry"])

    def accepted_ignore_entries(self) -> set[str]:
        entry = self.ignore_entry
        return {self.root_name, entry, f"/{self.root_name}", f"/{entry}"}

    def ensure_ignored(self) -> str:
        """Add the control directory to the project's ignore file once (D-18). Returns what was done."""
        ignore = self.workspace_root / str(self.spec["ignore_file"])
        entry = self.ignore_entry
        accepted = self.accepted_ignore_entries()
        if ignore.is_file():
            raw = ignore.read_bytes().decode("utf-8")
            if any(line.strip() in accepted for line in raw.splitlines()):
                return "present"
            newline = "\r\n" if "\r\n" in raw else "\n"
            separator = "" if raw == "" or raw.endswith(("\n", "\r")) else newline
            ignore.write_bytes((raw + separator + entry + newline).encode("utf-8"))
            return "added"
        if (self.workspace_root / ".git").exists():
            ignore.write_bytes((entry + "\n").encode("utf-8"))
            return "created"
        return _NO_GIT


@functools.lru_cache(maxsize=1)
def _bound_spec(_binding: int) -> Mapping[str, Any]:
    return app_ports.get_contract_repo().load("workspace-layout")


@functools.lru_cache(maxsize=1)
def _bound_tree(_binding: int) -> Mapping[str, Any]:
    return app_ports.get_contract_repo().load("document-tree")


def control_path(aaf_dir: Path, key: str) -> Path:
    """Resolve a named path for stages already given the control directory."""
    spec = _bound_spec(id(app_ports.get_contract_repo()))
    return aaf_dir / str(spec["paths"][key])


def default_document_root() -> str:
    """Primary document output root name from bound ``contracts/workspace-layout.yml``."""
    spec = _bound_spec(id(app_ports.get_contract_repo()))
    return str(spec["document_roots"][0]).strip("/")


def is_document_page(path: str) -> bool:
    """Use the same Markdown suffix for planned pages and signed tree verification."""
    return path.endswith(".md")


def default_document_prefix() -> str:
    """Primary document output root prefix with trailing slash (e.g. ``architecture/``)."""
    return f"{default_document_root()}/"


def default_run_report_rel() -> str:
    """Workspace-relative path of the run report from ``generated_files`` in ``workspace-layout.yml``."""
    spec = _bound_spec(id(app_ports.get_contract_repo()))
    for entry in spec.get("generated_files") or ():
        norm = str(entry).replace("\\", "/").lstrip("/")
        if norm.endswith("/RUN-REPORT.md") or norm == "RUN-REPORT.md":
            return norm
    return f"{default_document_prefix()}RUN-REPORT.md"


def domains_band_prefix() -> str:
    """Output-relative prefix for the ``domains_from_frames`` band declared in ``document-tree.yml``."""
    tree = _bound_tree(id(app_ports.get_contract_repo()))
    for band in tree.get("bands") or ():
        if isinstance(band, Mapping) and band.get("domains_from_frames"):
            bp = str(band.get("path") or "").strip("/")
            if bp:
                return f"{default_document_prefix()}{bp}/"
    return f"{default_document_prefix()}02-domains/"


def domains_static_subprefixes() -> tuple[str, ...]:
    """Subfolder prefixes under the domains band that belong to global skeleton slots, not dynamic domain leaves."""
    tree = _bound_tree(id(app_ports.get_contract_repo()))
    base = domains_band_prefix()
    prefixes: set[str] = set()
    for band in tree.get("bands") or ():
        if isinstance(band, Mapping) and band.get("domains_from_frames"):
            for slot in band.get("slots") or ():
                if isinstance(slot, Mapping):
                    rel = str(slot.get("path") or "").lstrip("/")
                    if "/" in rel:
                        prefixes.add(f"{base}{rel.split('/', 1)[0]}/")
    return tuple(sorted(prefixes))


def layout_for(workspace_root: Path | str) -> WorkspaceLayout:
    """The layout of ``workspace_root`` under the contract bound at the composition root."""
    return WorkspaceLayout(workspace_root, _bound_spec(id(app_ports.get_contract_repo())))


__all__ = [
    "WorkspaceLayout",
    "control_path",
    "default_document_prefix",
    "is_document_page",
    "default_document_root",
    "default_run_report_rel",
    "domains_band_prefix",
    "domains_static_subprefixes",
    "ensure_aaf_dir",
    "layout_for",
]
