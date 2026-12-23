"""Skill context broker and section-aware composer (CTX-001..006, E2E-15).

Invariants:
1. Section-aware selectors: loads targeted sections, never full-file dumping.
2. Token budget enforcement with clean section omission and provenance.
3. Secret scanning preflight: unredacted credentials immediately block composition.
4. Leader isolation: Leader receives metadata only, never the raw context text.
"""

from __future__ import annotations

import hashlib
import re
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Mapping

from architect_framework.application import ports as app_ports
from architect_framework.application.kernel.atomic_commit import extended
from architect_framework.application.runtime_defaults import CONTEXT_TOKEN_BUDGET as CONTEXT_TOKEN_BUDGET
from architect_framework.application.runtime_defaults import MAX_SECTIONS_PER_PACK as MAX_SECTIONS_PER_PACK
from architect_framework.application.runtime_defaults import setting
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import SchemaError, SecurityError
from architect_framework.domain.models.agent_roles import load_agents_from_dir
from architect_framework.domain.utils.credential_patterns import is_secret_path

FORBIDDEN_PACKAGE_PATTERNS = ("evaluations/**", "agents/**", "scripts/**", "README.md", "package.yml")


def _validate_limit(value: Any, limit: int, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1 or value > limit:
        raise SchemaError("ERR-LIMIT-EXCEEDED", f"{label} must be between 1 and {limit}, got {value!r}")
    return value


def _is_plugin_agent(name: str) -> bool:
    """True if name matches a registered plugin agent in `agents/*.md` (SPEC_10 S10.12, SPEC_04 S04.6)."""
    norm = name.strip()
    if not norm:
        return False
    return norm in load_agents_from_dir()



def is_forbidden_package_path(rel_path: Path | str) -> bool:
    """True if rel_path matches forbidden patterns (S10.8): evaluations/**, agents/**, scripts/**, README.md, package.yml."""
    posix = Path(rel_path).as_posix().lstrip("./")
    parts = Path(posix).parts
    if not parts:
        return False
    for part in parts:
        if part in ("evaluations", "agents", "scripts"):
            return True
    if parts[-1] in ("README.md", "package.yml"):
        return True
    return False


def check_package_integrity(leaf_dir: Path | str) -> tuple[str, list[str]]:
    """Check package.yml file digests against files present on disk (S10.8).

    Returns (status, modified_files) where status is 'verified', 'modified', or 'absent'.
    """
    base = Path(leaf_dir).resolve()
    pkg_file = base / "package.yml"
    if not pkg_file.is_file():
        return "absent", []
    try:
        data = app_ports.get_yaml_parser().safe_load(pkg_file.read_text(encoding="utf-8"))
    except Exception:
        return "modified", ["package.yml"]
    if not isinstance(data, dict):
        return "modified", ["package.yml"]

    modified: list[str] = []
    for entry in data.get("files") or []:
        if not isinstance(entry, dict):
            continue
        rel = entry.get("path")
        exp_sha = entry.get("sha256")
        if not rel or not exp_sha:
            continue
        target = base / rel
        if not target.is_file():
            modified.append(str(rel))
        else:
            try:
                if hashlib.sha256(target.read_bytes()).hexdigest() != exp_sha:
                    modified.append(str(rel))
            except OSError:
                modified.append(str(rel))

    c = data.get("contract") or {}
    if isinstance(c, dict) and c.get("path") and c.get("sha256"):
        target = base / c["path"]
        if not target.is_file():
            modified.append(str(c["path"]))
        else:
            try:
                if hashlib.sha256(target.read_bytes()).hexdigest() != c["sha256"]:
                    modified.append(str(c["path"]))
            except OSError:
                modified.append(str(c["path"]))

    if modified:
        return "modified", sorted(set(modified))
    return "verified", []


@dataclass(frozen=True)
class ContextSection:
    name: str
    content: str
    source_file: str
    token_estimate: int


@dataclass(frozen=True)
class SkillContextPack:
    job_id: str
    agent_id: str
    sections: list[ContextSection]
    total_tokens: int
    budget_limit: int
    omitted_sections: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "agent_id": self.agent_id,
            "sections": [asdict(s) for s in self.sections],
            "total_tokens": self.total_tokens,
            "budget_limit": self.budget_limit,
            "omitted_sections": self.omitted_sections,
        }


class SkillContextBroker:
    """Composes bounded, section-aware context packs for subagents."""

    def __init__(self, scanner: app_ports.ScannerPort | None = None) -> None:
        self.scanner = scanner or app_ports.get_scanner()

    @staticmethod
    def default_token_budget() -> int:
        """KRN-016: default context token budget constant (D-29)."""
        return int(setting("context_token_budget"))

    @staticmethod
    def default_max_sections() -> int:
        """Maximum matched sections included in one skill context pack (P12-02)."""
        return int(setting("max_sections_per_pack"))

    @staticmethod
    def estimate_tokens(text: str) -> int:
        return max(1, len(text) // 4)

    def extract_sections(self, markdown_text: str, source_label: str) -> dict[str, str]:
        sections: dict[str, str] = {}
        curr_name = "preamble"
        curr_lines: list[str] = []

        for line in markdown_text.splitlines():
            m = re.match(r"^#{1,3}\s+(.+)$", line)
            if m:
                if curr_lines:
                    sections[curr_name] = "\n".join(curr_lines).strip()
                    curr_lines = []
                curr_name = m.group(1).strip().lower().replace(" ", "_")
            else:
                curr_lines.append(line)

        if curr_lines:
            sections[curr_name] = "\n".join(curr_lines).strip()

        return sections

    def compose_pack(
        self,
        job_id: str,
        agent_id: str,
        sources: Mapping[str, str | Path],
        selectors: list[str],
        token_budget: int | None = None,
        max_sections: int | None = None,
    ) -> SkillContextPack:
        budget = (
            self.default_token_budget()
            if token_budget is None
            else _validate_limit(token_budget, CONTEXT_TOKEN_BUDGET, "token_budget")
        )
        sec_cap = (
            self.default_max_sections()
            if max_sections is None
            else _validate_limit(max_sections, MAX_SECTIONS_PER_PACK, "max_sections")
        )
        selected_sections: list[ContextSection] = []
        omitted: list[str] = []
        current_tokens = 0

        for source_name, source_path in sources.items():
            path = Path(source_path)
            if not path.exists() or not path.is_file():
                continue
            # Secret scan preflight (path classification happens before opening the file)
            findings = self.scanner.scan_path(path)
            if findings:
                raise SecurityError("ERR-SECRET-IN-ARTIFACT", f"Secret detected in context source {path}: {findings}")
            content = path.read_text(encoding="utf-8", errors="ignore")
            file_sections = self.extract_sections(content, source_name)
            seen_keys: set[str] = set()
            for sel in selectors:
                clean_sel = sel.strip().lower().replace(" ", "_")
                for s_key, s_content in file_sections.items():
                    sec_id = f"{source_name}:{s_key}"
                    if sec_id in seen_keys:
                        continue
                    if clean_sel in s_key or s_key in clean_sel:
                        seen_keys.add(sec_id)
                        cost = self.estimate_tokens(s_content)
                        if len(selected_sections) >= sec_cap:
                            omitted.append(f"{sec_id} (exceeds max_sections {sec_cap})")
                        elif current_tokens + cost <= budget:
                            sec = ContextSection(name=sec_id, content=s_content, source_file=str(path), token_estimate=cost)
                            selected_sections.append(sec)
                            current_tokens += cost
                        else:
                            omitted.append(f"{sec_id} (est. {cost} tokens)")

        return SkillContextPack(
            job_id=job_id, agent_id=agent_id, sections=selected_sections,
            total_tokens=current_tokens, budget_limit=budget, omitted_sections=omitted,
        )

    @staticmethod
    def leaf_inputs(leaf_key: str, frame_catalog: app_ports.FrameCatalogPort | None = None) -> dict[str, Any]:
        """Read declared inputs of `leaf_key` from the derived catalog (S10.7)."""
        cat = frame_catalog or app_ports.get_frame_catalog()
        derived = cat.derived()
        inputs = derived.get("inputs") or {}
        value = (inputs.get("leaves") or {}).get(leaf_key, {})
        if not isinstance(value, dict):
            raise SchemaError("ERR-FRAME-INVALID", f"the derived inputs of leaf {leaf_key!r} are not a mapping")
        return value

    def resolve_leaf_context(
        self,
        node: Mapping[str, Any],
        workspace_root: Path | str,
        frame_catalog: app_ports.FrameCatalogPort | None = None,
        run_id: str | None = None,
        environ: Any = None,
        home: Path | None = None,
        leaf_dir: Path | None = None,
        origin_root: Path | None = None,
        derived: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Build the job context block from the owning leaf's context_loading (S10.8, S04.6).

        Copies selected leaf and root _shared files into the run's derived folder in the workspace.
        Returns context dict: {leaf_key, root, always_load, references_index, never_load_as_authority, package_status, missing_context}.
        """
        ws = Path(workspace_root).resolve()
        path = str(node.get("path", ""))
        owner_skill = str(node.get("owner_skill") or "")
        kind = str(node.get("kind", ""))

        cat = frame_catalog
        if derived is None and leaf_dir is None:
            try:
                from architect_framework.application.catalog_pin import pinned_digest  # noqa: PLC0415

                cat = cat or app_ports.get_frame_catalog()
                pinned = pinned_digest(ws, run_id)
                derived = cat.derived(run={"catalog_digest": pinned} if pinned else None, environ=environ, home=home)
            except RuntimeError:
                derived = None

        matched_leaf: dict[str, Any] | None = None
        if derived and leaf_dir is None:
            manifest_leaves = list((derived.get("manifest") or {}).get("leaves") or [])
            manifest_by_key = {str(l.get("key")): l for l in manifest_leaves if l.get("key")}
            leaves: list[dict[str, Any]] = []
            cat_data = derived.get("catalog") or {}
            for gk, kv in (("domains", "domain"), ("task_families", "task")):
                for group in cat_data.get(gk) or []:
                    for l in group.get("leaves") or []:
                        m = manifest_by_key.get(str(l.get("key")), {})
                        leaves.append({**m, **l, "kind": l.get("kind") or kv})
            if not leaves:
                leaves = manifest_leaves
            is_task = kind == "task"
            from architect_framework.application.workspace_layout import (  # noqa: PLC0415
                domains_band_prefix,
                domains_static_subprefixes,
            )

            dom_prefix = domains_band_prefix()
            static_subs = domains_static_subprefixes()
            is_domain = not is_task and (
                kind == "domain"
                or (path.startswith(dom_prefix) and not any(path.startswith(sp) for sp in static_subs))
            )

            query = owner_skill.strip()
            if query:
                key_matches = [l for l in leaves if str(l.get("key") or "") == query]
                if key_matches:
                    matched_leaf = key_matches[0]
                else:
                    id_matches = [l for l in leaves if str(l.get("skill_id") or l.get("id") or "") == query]
                    if len(id_matches) > 1:
                        keys = sorted(str(l.get("key") or "") for l in id_matches)
                        raise SchemaError("ERR-FRAME-INVALID", f"the leaf name {query!r} appears multiple times ({', '.join(keys)}); ambiguous lookup")
                    if len(id_matches) == 1:
                        matched_leaf = id_matches[0]

            if matched_leaf:
                if is_domain and matched_leaf.get("kind") != "domain":
                    matched_leaf = None
                elif is_task and matched_leaf.get("kind") != "task":
                    matched_leaf = None

            if matched_leaf is None:
                if is_domain:
                    raise SchemaError("ERR-FRAME-INVALID", f"domain page {path!r} owner {owner_skill!r} matches no active leaf")
                if is_task:
                    raise SchemaError("ERR-FRAME-INVALID", f"task page {path!r} owner {owner_skill!r} matches no active leaf")
                if not _is_plugin_agent(query):
                    raise SchemaError("ERR-FRAME-INVALID", f"page {path!r} owner {owner_skill!r} matches no active leaf and is not a plugin agent")

        # If global page or no leaf matched
        if leaf_dir is None and matched_leaf is None:
            return {
                "leaf_key": "",
                "root": "",
                "always_load": [],
                "references_index": [],
                "never_load_as_authority": [],
                "package_status": "absent",
                "missing_context": [],
            }

        # Resolve paths
        if leaf_dir is not None:
            target_leaf_dir = Path(leaf_dir).resolve()
            target_origin_root = Path(origin_root).resolve() if origin_root else target_leaf_dir.parent.parent
            leaf_key = str(node.get("leaf_key") or node.get("owner_skill") or target_leaf_dir.name)
            subpath = target_leaf_dir.name
        else:
            assert matched_leaf is not None
            leaf_key = str(matched_leaf["key"])
            origin = matched_leaf.get("origin_root") or getattr(cat, "exported_skills_dir", None)
            if not origin:
                raise SchemaError("ERR-FRAME-INVALID", f"leaf {leaf_key!r} names no origin root")
            target_origin_root = Path(origin)
            subpath = leaf_key.split(":", 1)[1] if ":" in leaf_key else leaf_key
            kind_dir = "domains" if matched_leaf.get("kind") == "domain" else "tasks"
            target_leaf_dir = (target_origin_root / kind_dir / subpath).resolve()

        shared_dir = (target_origin_root / "_shared").resolve()

        # Find workspace derived folder
        layout = layout_for(ws)
        derived_root = layout.path("derived_dir")
        catalog_digest = (derived.get("catalog_digest") if derived else None) or "active"
        run_derived_dir = derived_root / catalog_digest
        extended(run_derived_dir).mkdir(parents=True, exist_ok=True)

        leaf_copy_dir = run_derived_dir / "packages" / subpath
        shared_copy_dir = run_derived_dir / "packages" / "_shared"
        extended(leaf_copy_dir).mkdir(parents=True, exist_ok=True)

        root_rel = leaf_copy_dir.relative_to(ws).as_posix()

        # Package integrity
        package_status, _ = check_package_integrity(target_leaf_dir)

        # Read skill-contract.yml (with Contract 2.2 base-contract extends inheritance)
        contract_file = target_leaf_dir / "skill-contract.yml"
        raw_always: list[str] = []
        never_load_as_authority: list[str] = []
        if contract_file.is_file():
            try:
                yaml_parser = app_ports.get_yaml_parser()
                cdata = yaml_parser.safe_load(contract_file.read_text(encoding="utf-8")) or {}
                extends = cdata.get("extends")
                base_cload: dict[str, Any] = {}
                if isinstance(extends, str) and extends.strip():
                    rel_ext = Path(extends.strip())
                    if not rel_ext.is_absolute() and ":" not in extends and ".." not in rel_ext.parts:
                        if cat is None:
                            try:
                                cat = app_ports.get_frame_catalog()
                            except RuntimeError:
                                cat = None
                        for base_root in (target_origin_root, getattr(cat, "exported_skills_dir", None)):
                            if isinstance(base_root, Path):
                                root_res = base_root.resolve()
                                cand_base = (root_res / rel_ext).resolve()
                                if str(cand_base).startswith(str(root_res)) and cand_base.is_file() and not cand_base.is_symlink():
                                    bdata = yaml_parser.safe_load(cand_base.read_text(encoding="utf-8")) or {}
                                    if isinstance(bdata, dict) and isinstance(bdata.get("context_loading"), dict):
                                        base_cload = bdata["context_loading"]
                                    break
                raw_leaf_cload = cdata.get("context_loading")
                leaf_cload: dict[str, Any] = dict(raw_leaf_cload) if isinstance(raw_leaf_cload, dict) else {}
                cload: dict[str, Any] = {**base_cload, **leaf_cload}
                raw_always = list(cload.get("always_load") or [])
                never_load_as_authority = list(cload.get("never_load_as_authority") or [])
            except (OSError, app_ports.YamlParseError):
                raw_always, never_load_as_authority = [], []

        always_load: list[dict[str, str]] = []
        missing_context: list[str] = []
        loaded_leaf_rel_paths: set[str] = set()

        for item in raw_always:
            # Traversal / security check (AC6)
            p_item = Path(item)
            if p_item.is_absolute() or ":" in item or ".." in p_item.parts:
                raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Pointer outside leaf/root refused: {item}")

            norm_item = item.replace("\\", "/")
            shared_rel = norm_item[len("_shared/"):] if norm_item.startswith("_shared/") else item
            cand_leaf = (target_leaf_dir / item).resolve()
            cand_shared = (shared_dir / shared_rel).resolve() if shared_dir.is_dir() else None
            leaf_ok = str(cand_leaf).startswith(str(target_leaf_dir))
            shared_ok = cand_shared is not None and str(cand_shared).startswith(str(shared_dir))
            if not leaf_ok and not shared_ok:
                raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Pointer outside leaf/root refused: {item}")

            if is_forbidden_package_path(item) or is_secret_path(item):
                continue

            src_file: Path | None = None
            dest_file: Path | None = None
            if not norm_item.startswith("_shared/") and (target_leaf_dir / item).is_file():
                src_file = target_leaf_dir / item
                dest_file = leaf_copy_dir / item
                loaded_leaf_rel_paths.add(Path(item).as_posix())
            elif shared_dir.is_dir() and (shared_dir / shared_rel).is_file():
                src_file = shared_dir / shared_rel
                dest_file = shared_copy_dir / shared_rel
            else:
                missing_context.append(item)
                continue

            dest_io = extended(dest_file)
            dest_io.parent.mkdir(parents=True, exist_ok=True)
            if not dest_io.exists():
                shutil.copy2(extended(src_file), dest_io)
            sha256 = hashlib.sha256(dest_io.read_bytes()).hexdigest()
            always_load.append({"path": dest_file.relative_to(ws).as_posix(), "sha256": sha256})

        # References index
        references_index: list[dict[str, Any]] = []
        ref_dir = target_leaf_dir / "references"
        if ref_dir.is_dir():
            for ref_path in sorted(ref_dir.rglob("*.md")):
                rel_in_leaf = ref_path.relative_to(target_leaf_dir).as_posix()
                if is_forbidden_package_path(rel_in_leaf) or is_secret_path(rel_in_leaf):
                    continue
                if rel_in_leaf in loaded_leaf_rel_paths:
                    continue
                dest_ref = leaf_copy_dir / rel_in_leaf
                ref_io = extended(dest_ref)
                ref_io.parent.mkdir(parents=True, exist_ok=True)
                if not ref_io.exists():
                    shutil.copy2(extended(ref_path), ref_io)

                first_heading = ""
                try:
                    for line in ref_io.read_text(encoding="utf-8", errors="replace").splitlines():
                        s = line.strip()
                        if s.startswith("#"):
                            first_heading = s.lstrip("#").strip()
                            break
                except OSError:
                    first_heading = ""

                references_index.append({"path": dest_ref.relative_to(ws).as_posix(), "first_heading": first_heading, "bytes": ref_io.stat().st_size})

        return {
            "leaf_key": leaf_key,
            "root": root_rel,
            "always_load": always_load,
            "references_index": references_index,
            "never_load_as_authority": never_load_as_authority,
            "package_status": package_status,
            "missing_context": missing_context,
        }


__all__ = [
    "CONTEXT_TOKEN_BUDGET", "ContextSection", "FORBIDDEN_PACKAGE_PATTERNS", "MAX_SECTIONS_PER_PACK",
    "SkillContextBroker", "SkillContextPack", "check_package_integrity", "is_forbidden_package_path",
]
