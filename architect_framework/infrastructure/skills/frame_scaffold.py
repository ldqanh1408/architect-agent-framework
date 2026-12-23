"""Scaffold minimal frame descriptors for domain, archetype, and task leaves (P04-18, S10.12, S20.9)."""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Mapping

import yaml

from architect_framework.domain.errors import AafError, SchemaError, SecurityError
from architect_framework.infrastructure.skills import catalog_deriver, skill_roots

DOMAIN_CONTRACT_TEMPLATE = """\
# Skill contract descriptor for {leaf}
schema_version: '{schema_version}'
contract_version: '{contract_version}'
extends: _shared/contracts/base-skill-contract.yml
skill: {leaf}
kind: domain
cluster_id: {group}
profile_pack: core
role: Architecture role for {leaf}
standards_refs:
  - {standard_ref}
concerns:
  - Architecture concerns for {leaf}
fast_exit_criteria:
  - primary architectural deliverable is verified against workspace evidence
negative_triggers:
  - out of scope for {leaf}
ssot_authority:
  canonical_topics:
    - {leaf}-seams
  delta_only_topics: []
triggers:
  - {trigger}
inputs:
  - name: workspace
    type: md
    required: true
    source: workspace
owns:
  - "{domains_prefix}{group}/{{submodule}}/{leaf}/"
required_outputs:
  - path: "00-overview.md"
    page_class: overview
    diataxis_quadrant: explanation
typed_handoffs:
  consumes: []
  produces: []
skill_blocking_conditions:
  - code: MISSING-AUTHORITY
    when: Context missing
"""

WORKSPACE_TEMPLATE_TEMPLATE = """\
# Workspace template descriptor for {leaf}
schema_version: '{schema_version}'
skill: {leaf}
cluster: {group}
kind: domain
profile_pack: core
domain_role: specialist
owns_root: {domains_prefix}{group}/{{submodule}}/{leaf}/
slots:
  - slot_id: {slot_id}
    path: 00-overview.md
    page_class: overview
    diataxis_quadrant: explanation
    template: _shared/assets/output-template-overview.md
    id_prefix: OVERVIEW
    obligation: required
    when: always
output_module_resolution:
  archetype: {leaf}
  basis: named-archetype
  basis_note: Domain archetype derived from {leaf} scaffold descriptor.
output_modules:
  - module_id: primary-overview
    path: 00-overview.md
    page_class: overview
    diataxis_quadrant: explanation
    template: _shared/assets/output-template-overview.md
    id_prefix: OVERVIEW
    obligation: required
    when: always
  - module_id: verification-gate
    path: 99-fitness.md
    page_class: verification
    diataxis_quadrant: reference
    template: _shared/assets/output-template-fitness.md
    id_prefix: FIT
    obligation: required
    when: always
forbidden_slots: []
checklist_gates:
  - gate: overview-present
    check: primary overview slot authored
"""

TASK_CONTRACT_TEMPLATE = """\
# Skill contract descriptor for {leaf}
schema_version: '{schema_version}'
contract_version: '{contract_version}'
extends: _shared/contracts/base-skill-contract.yml
skill: {leaf}
kind: task
family_id: {group}
profile_pack: core
role: Task role for {leaf}
standards_refs:
  - {standard_ref}
concerns:
  - Task concerns for {leaf}
fast_exit_criteria:
  - task deliverable is verified against workspace evidence
negative_triggers:
  - out of scope for {leaf}
ssot_authority:
  canonical_topics:
    - {leaf}-deliverable
  delta_only_topics: []
triggers:
  - {trigger}
inputs:
  - name: workspace
    type: md
    required: true
    source: workspace
owns:
  - "{owns_pattern}"
required_outputs:
  - path: "{output_path}"
    page_class: {page_class}
    diataxis_quadrant: reference
typed_handoffs:
  consumes: []
  produces: []
skill_blocking_conditions:
  - code: MISSING-AUTHORITY
    when: Context missing
"""


def _default_plugin_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _base_contract_defaults(plugin_root: Path) -> dict[str, str]:
    bsc_path = plugin_root / "exported_skills" / "_shared" / "contracts" / "base-skill-contract.yml"
    bsc = yaml.safe_load(bsc_path.read_text(encoding="utf-8")) or {} if bsc_path.is_file() else {}
    std_refs = bsc.get("standards_refs") or []
    if not std_refs:
        std_refs = ["ISO/IEC/IEEE 42010:2022"]
    return {
        "schema_version": str(bsc.get("schema_version") or "2026.11"),
        "contract_version": str(bsc.get("contract_version") or "2.2"),
        "standard_ref": str(std_refs[0]),
    }


def _next_group_number(base_folder: Path, bundled_folder: Path) -> int:
    highest = 0
    for root in (base_folder, bundled_folder):
        if root.is_dir():
            for child in root.iterdir():
                if child.is_dir():
                    match = re.match(r"^(\d{2})[_-]", child.name)
                    if match:
                        highest = max(highest, int(match.group(1)))
    return highest + 1


def _resolve_prop_pattern(schema: dict[str, Any], props: dict[str, Any], key: str) -> str:
    spec = props.get(key) or {}
    if isinstance(spec, dict) and "pattern" in spec:
        return str(spec["pattern"])
    ref = spec.get("$ref") if isinstance(spec, dict) else None
    if isinstance(ref, str) and ref.startswith("#/$defs/"):
        target = (schema.get("$defs") or {}).get(ref.split("/")[-1]) or {}
        if "pattern" in target:
            return str(target["pattern"])
    raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Schema property {key!r} has no pattern")


def _load_schema_patterns(plugin_root: Path) -> tuple[str, str, str]:
    schema_path = plugin_root / "contracts" / "schemas" / "skill-contract-frame.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    props = schema.get("properties")
    if not props and isinstance(schema.get("oneOf"), list) and schema["oneOf"]:
        props = schema["oneOf"][0].get("properties", {})
    props = props or {}
    leaf_pattern = _resolve_prop_pattern(schema, props, "skill")
    cluster_pattern = _resolve_prop_pattern(schema, props, "cluster_id")
    family_pattern = _resolve_prop_pattern(schema, props, "family_id")
    return leaf_pattern, cluster_pattern, family_pattern


def _output_root_prefix(plugin_root: Path) -> str:
    wl_file = plugin_root / "contracts" / "workspace-layout.yml"
    if wl_file.is_file():
        wl = yaml.safe_load(wl_file.read_text(encoding="utf-8")) or {}
        roots = wl.get("document_roots") or []
        if roots:
            return str(roots[0]).strip("/") + "/"
    return catalog_deriver.ARCHITECTURE_ROOT


def _assembled_tree(plugin_root: Path) -> Mapping[str, Any] | None:
    skill_root = plugin_root / "exported_skills"
    schema_path = plugin_root / "contracts" / "schemas" / "document-tree.schema.json"
    if not skill_root.is_dir() or not schema_path.is_file():
        return None
    return catalog_deriver.assemble_document_tree_from_root(skill_root, schema_path)


def _domains_band_prefix(plugin_root: Path) -> str:
    out_pfx = _output_root_prefix(plugin_root)
    tree = _assembled_tree(plugin_root)
    if tree:
        for band in tree.get("bands") or ():
            if isinstance(band, Mapping) and band.get("domains_from_frames") and band.get("path"):
                return f"{out_pfx}{str(band['path']).strip('/')}/"
    return f"{out_pfx}02-domains/"


def _task_output_from_tree(plugin_root: Path, leaf: str) -> tuple[str, str, str]:
    tree = _assembled_tree(plugin_root)
    if not tree:
        raise SchemaError("ERR-FRAME-INVALID", "No populated band slot found in skill-assembled document tree")
    out_pfx = _output_root_prefix(plugin_root)
    bands = [b for b in tree.get("bands", []) if b.get("path") and b.get("slots")]
    for band in bands:
        for slot in band.get("slots", []):
            slot_path = slot.get("path", "")
            parent_part = slot_path.rsplit("/", 1)[0] if "/" in slot_path else ""
            if "{" in slot_path and "{" not in parent_part:
                rel = re.sub(r"\{[^}]+\}", leaf, slot_path)
                full = f"{out_pfx}{band['path']}{rel}"
                owns_pat = f"{out_pfx}{band['path']}**/{leaf}.md"
                return full, slot.get("page_class", "overview"), owns_pat
    for band in bands:
        for slot in band.get("slots", []):
            slot_path = slot.get("path", "")
            if "{" in slot_path:
                rel = re.sub(r"\{[^}]+\}", leaf, slot_path)
                full = f"{out_pfx}{band['path']}{rel}"
                owns_pat = f"{out_pfx}{band['path']}**/{leaf}.md"
                return full, slot.get("page_class", "overview"), owns_pat
    if bands:
        band = bands[0]
        slot = band.get("slots", [])[0]
        full = f"{out_pfx}{band['path']}{slot['path']}"
        owns_pat = f"{out_pfx}{band['path']}**"
        return full, slot.get("page_class", "overview"), owns_pat
    raise SchemaError("ERR-FRAME-INVALID", "No populated band slot found in skill-assembled document tree")


def _is_root_configured(root: Path, environ: Mapping[str, str] | None = None, home: Path | None = None) -> bool:
    configured, _ = skill_roots.user_roots(environ=environ, home=home)
    target = root.resolve()
    return any(Path(p).resolve() == target for p in configured)


def _resolve_names(kind: str, identifier: str, root: Path, plugin_root: Path) -> tuple[str, str]:
    if not identifier or not identifier.strip():
        raise SchemaError("ERR-FRAME-INVALID", f"Invalid identifier {identifier!r}: identifier cannot be empty")
    if " " in identifier or "\\" in identifier:
        raise SchemaError("ERR-FRAME-INVALID", f"Invalid identifier {identifier!r}: spaces and backslashes are not allowed")

    bundled_domains = plugin_root / "exported_skills" / "domains"
    bundled_tasks = plugin_root / "exported_skills" / "tasks"
    root_domains = root / "domains"
    root_tasks = root / "tasks"

    leaf_pattern, cluster_pattern, family_pattern = _load_schema_patterns(plugin_root)
    group_pattern = cluster_pattern if kind in ("domain", "archetype") else family_pattern

    if "/" in identifier:
        parts = identifier.split("/")
        if len(parts) != 2:
            raise SchemaError("ERR-FRAME-INVALID", f"Invalid identifier {identifier!r}: must be exactly <group>/<leaf>")
        group, leaf = parts
    else:
        name = identifier
        if kind == "domain":
            if re.match(r"^\d{2}[_-]", name):
                group = name.replace("_", "-")
                leaf = re.split(r"[_-]", name, maxsplit=1)[1]
            else:
                next_num = _next_group_number(root_domains, bundled_domains)
                group = f"{next_num:02d}-{name.replace('_', '-')}"
                leaf = name.replace("_", "-")
        elif kind == "task":
            if re.match(r"^\d{2}[_-]", name):
                group = name.replace("_", "-")
                leaf = re.split(r"[_-]", name, maxsplit=1)[1]
            else:
                next_num = _next_group_number(root_tasks, bundled_tasks)
                group = f"{next_num:02d}-{name.replace('_', '-')}"
                leaf = name.replace("_", "-")
        elif kind == "archetype":
            raise SchemaError(
                "ERR-FRAME-INVALID",
                f"Invalid identifier {identifier!r}: an archetype must specify an existing domain folder (<group>/<leaf>)",
            )
        else:
            group = name
            leaf = name

    if not group or not leaf or ".." in (group, leaf) or "/" in group or "/" in leaf:
        raise SchemaError("ERR-FRAME-INVALID", f"Invalid identifier {identifier!r}: each part must be a single path segment")
    if not re.fullmatch(group_pattern, group):
        raise SchemaError("ERR-FRAME-INVALID", f"Invalid identifier {identifier!r}: group {group!r} does not match schema pattern {group_pattern}")
    if not re.fullmatch(leaf_pattern, leaf):
        raise SchemaError("ERR-FRAME-INVALID", f"Invalid identifier {identifier!r}: leaf {leaf!r} does not match schema pattern {leaf_pattern}")

    if kind == "archetype":
        domain_exists = (root_domains / group).is_dir() or (bundled_domains / group).is_dir()
        if not domain_exists:
            raise SchemaError(
                "ERR-FRAME-INVALID",
                f"domain folder '{group}' does not exist; an archetype needs an existing domain folder",
            )

    return group, leaf


def _validate_new_leaf(
    base_root: Path,
    folder_type: str,
    group: str,
    leaf: str,
    resolved_plugin: Path,
    environ: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> None:
    env = dict(environ) if environ is not None else dict(os.environ)
    curr_roots = env.get("AAF_SKILL_ROOTS")
    if curr_roots:
        roots_str = f"{base_root}{os.pathsep}{curr_roots}"
    else:
        roots_str = str(base_root)
    env["AAF_SKILL_ROOTS"] = roots_str

    roots = skill_roots.resolve(resolved_plugin / "exported_skills", environ=env, home=home)
    derived = catalog_deriver.derive(roots, resolved_plugin)
    manifest = json.loads(derived["files"]["manifest.json"].decode("utf-8"))
    target_dir = (base_root / folder_type / group / leaf).resolve()
    rel_expected = f"{folder_type}/{group}/{leaf}"

    for rej in manifest.get("rejected", []):
        rej_path = rej.get("path", "")
        rej_sid = rej.get("skill_id")
        matches_path = False
        if Path(rej_path).is_absolute() and Path(rej_path).resolve() == target_dir:
            matches_path = True
        elif rej_path in (rel_expected, f"{group}/{leaf}"):
            matches_path = True

        if matches_path or (rej_sid == leaf and group in rej_path):
            code = rej.get("code", "ERR-FRAME-INVALID")
            reason = rej.get("reason", "new leaf failed derivation")
            raise SchemaError(code, f"New leaf failed derivation: {reason}")


def scaffold_leaf(
    kind: str,
    identifier: str,
    root: Path | str,
    plugin_root: Path | str | None = None,
    environ: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> dict[str, Any]:
    """Scaffold a new frame leaf with S10.12 minimal descriptors."""
    if kind not in ("domain", "archetype", "task"):
        raise SchemaError("ERR-FRAME-INVALID", f"kind must be domain, archetype, or task, got {kind!r}")

    base_root = Path(root).resolve()
    resolved_plugin = Path(plugin_root).resolve() if plugin_root else _default_plugin_root()

    group, leaf = _resolve_names(kind, identifier, base_root, resolved_plugin)

    folder_type = "domains" if kind in ("domain", "archetype") else "tasks"
    allowed_parent = (base_root / folder_type).resolve()
    target_dir = (allowed_parent / group / leaf).resolve()

    try:
        target_dir.relative_to(allowed_parent)
    except ValueError:
        raise SchemaError("ERR-FRAME-INVALID", f"Target directory {target_dir} is not inside {allowed_parent}")

    if target_dir == allowed_parent or allowed_parent not in target_dir.parents:
        raise SchemaError("ERR-FRAME-INVALID", f"Target directory {target_dir} is not inside {allowed_parent}")

    allowed_parent_existed = allowed_parent.is_dir()
    group_dir = allowed_parent / group
    group_dir_existed = group_dir.is_dir()
    target_dir_existed = target_dir.is_dir()

    # AC2: an existing leaf is never overwritten
    if target_dir_existed and any(target_dir.iterdir()):
        raise SchemaError("ERR-FRAME-INVALID", f"leaf already exists at {target_dir}; an existing leaf is never overwritten")

    files_written: list[Path] = []
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        trigger_word = leaf.split("-")[0] if "-" in leaf else leaf

        defaults = _base_contract_defaults(resolved_plugin)
        domains_prefix = _domains_band_prefix(resolved_plugin)
        if kind in ("domain", "archetype"):
            contract_path = target_dir / "skill-contract.yml"
            contract_content = DOMAIN_CONTRACT_TEMPLATE.format(
                leaf=leaf,
                group=group,
                trigger=trigger_word,
                domains_prefix=domains_prefix,
                **defaults,
            )
            contract_path.write_text(contract_content, encoding="utf-8")
            files_written.append(contract_path)

            template_path = target_dir / "workspace-template.yml"
            template_content = WORKSPACE_TEMPLATE_TEMPLATE.format(
                leaf=leaf,
                group=group,
                slot_id=f"{leaf}-overview",
                domains_prefix=domains_prefix,
                schema_version=defaults["schema_version"],
            )
            template_path.write_text(template_content, encoding="utf-8")
            files_written.append(template_path)
        else:
            output_path, page_class, owns_pat = _task_output_from_tree(resolved_plugin, leaf)
            contract_path = target_dir / "skill-contract.yml"
            contract_content = TASK_CONTRACT_TEMPLATE.format(
                leaf=leaf,
                group=group,
                trigger=trigger_word,
                output_path=output_path,
                page_class=page_class,
                owns_pattern=owns_pat,
                **defaults,
            )
            contract_path.write_text(contract_content, encoding="utf-8")
            files_written.append(contract_path)

        # Validate with catalog_deriver.derive
        _validate_new_leaf(base_root, folder_type, group, leaf, resolved_plugin, environ=environ, home=home)
    except (AafError, SecurityError, OSError, ValueError):
        for f in files_written:
            if f.is_file():
                f.unlink(missing_ok=True)
        if not target_dir_existed and target_dir.is_dir():
            target_dir.rmdir()
        if not group_dir_existed and group_dir.is_dir() and not any(group_dir.iterdir()):
            group_dir.rmdir()
        if not allowed_parent_existed and allowed_parent.is_dir() and not any(allowed_parent.iterdir()):
            allowed_parent.rmdir()
        raise

    is_configured = _is_root_configured(base_root, environ=environ, home=home)
    if is_configured:
        next_step = "leaf is ready; run architect-runtime skills list"
    else:
        next_step = f"architect-runtime config add skill-root {base_root}"

    output_text = (
        f"Created {kind} leaf '{group}/{leaf}' at {target_dir}.\n"
        f"Validation: valid (passes derivation)\n"
        f"Next step: {next_step}"
    )

    return {
        "status": "SUCCESS",
        "kind": kind,
        "group": group,
        "leaf": leaf,
        "target_dir": target_dir,
        "files": files_written,
        "valid": True,
        "configured": is_configured,
        "next_step": next_step,
        "output_text": output_text,
    }


def run_skills_new(
    words: list[str],
    root: str | None = None,
    plugin_root: Path | str | None = None,
    environ: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> int:
    """CLI handler for `skills new <domain|archetype|task> <id> --root <path>`."""
    args = list(words)
    if root is None and "--root" in args:
        idx = args.index("--root")
        if idx + 1 < len(args):
            root = args[idx + 1]
            args = args[:idx] + args[idx + 2 :]
        else:
            args = args[:idx]

    if not root:
        print("Error: --root <path> is required", file=sys.stderr)
        return 2

    if not args:
        print("Error: skills new takes <domain|archetype|task> <id> --root <path>", file=sys.stderr)
        return 2

    kind = args[0]
    identifier = " ".join(args[1:]) if len(args) > 1 else ""
    if not identifier:
        print("Error: skills new takes <domain|archetype|task> <id> --root <path>", file=sys.stderr)
        return 2

    try:
        res = scaffold_leaf(
            kind,
            identifier,
            root=root,
            plugin_root=plugin_root,
            environ=environ,
            home=home,
        )
        print(res["output_text"])
        return 0
    except (AafError, SecurityError) as exc:
        msg = getattr(exc, "message", str(exc))
        print(f"Error: {msg}", file=sys.stderr)
        return 2
