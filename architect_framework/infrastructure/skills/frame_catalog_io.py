"""Frame descriptor parsing, schema validation caches and the descriptor-pair loader."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path, PurePosixPath
from typing import Any

from typing import TYPE_CHECKING

from architect_framework.domain.utils.lazy_import import lazy_module

if TYPE_CHECKING:
    import jsonschema
else:
    jsonschema = lazy_module("jsonschema")
import yaml

from architect_framework.domain.errors import SchemaError, SecurityError


def resolve_plugin_root(plugin_root: Path | str | None) -> Path:
    """Only the explicit plugin or the installed framework can supply trusted assets."""
    return Path(plugin_root).resolve() if plugin_root is not None else Path(__file__).resolve().parents[3]


EXPORTED_SKILLS_ROOT = "exported_skills"
SCHEMA_ROOT = "contracts/schemas"
CANONICAL_SHARED_ROOT = "exported_skills/_shared"
FRAME_ROOTS: dict[str, str] = {"domain": "exported_skills/domains", "task": "exported_skills/tasks"}
CONTRACT_FILE = "skill-contract.yml"
TEMPLATE_FILE = "workspace-template.yml"
DESCRIPTOR_PAIR = (CONTRACT_FILE, TEMPLATE_FILE)  # the descriptors of a domain leaf; a task leaf has the contract only (SPEC_10 S10.1)
SCHEMA_FILES = {CONTRACT_FILE: "skill-contract-frame.schema.json", TEMPLATE_FILE: "workspace-template-frame.schema.json"}
LEAF_KIND_BY_FOLDER = {"domains": "domain", "tasks": "task"}

# libyaml parses frame descriptors several times faster than the pure-Python loader.
# Both loaders implement the same safe YAML subset, so results are identical.
YAML_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)

class _UniqueKeyLoader(YAML_LOADER):  # type: ignore[misc,valid-type]
    """The same safe loader, but a mapping that repeats a key is an error instead of the last value winning (port of the v4 UniqueLoader)."""

    def construct_mapping(self, node: Any, deep: bool = False) -> dict[Any, Any]:
        seen: set[Any] = set()
        for key_node, _value in node.value:
            try:
                key = self.construct_object(key_node, deep=True)
                hash(key)
            except TypeError:
                continue
            if key in seen:
                raise yaml.constructor.ConstructorError(None, None, f"duplicate key {key!r}", key_node.start_mark)
            seen.add(key)
        return super().construct_mapping(node, deep)  # type: ignore[no-any-return]


# Draft 2020-12 meta-schema validation of a schema costs tens of milliseconds; a schema file is
# checked once per content hash per process and its compiled validator is reused.
_VALIDATORS: dict[str, jsonschema.Draft202012Validator] = {}


def _validator_for(schema_bytes: bytes, label: str) -> jsonschema.Draft202012Validator:
    """Return the compiled validator for this exact schema content, checking the schema once."""
    key = hashlib.sha256(schema_bytes).hexdigest()
    validator = _VALIDATORS.get(key)
    if validator is None:
        try:
            schema = json.loads(schema_bytes.decode("utf-8"))
            jsonschema.Draft202012Validator.check_schema(schema)
        except (ValueError, jsonschema.SchemaError) as exc:
            raise SchemaError(
                "ERR-SCHEMA-VALIDATION-FAILED", f"Invalid frame descriptor schema {label}: {exc}"
            ) from exc
        validator = _VALIDATORS[key] = jsonschema.Draft202012Validator(schema)
    return validator


# YAML mappings by content hash, and validated descriptors by (descriptor sha256, schema sha256).
# A file is parsed and validated once per process for its exact content; any edit changes the
# hash and is parsed again. Cached values are read-only by convention: every consumer in this
# package only reads them.
_PARSED_YAML: dict[str, dict[str, Any]] = {}
_DESCRIPTORS: dict[tuple[str, str], dict[str, Any]] = {}


def _parse_yaml_bytes(raw: bytes, label: str) -> dict[str, Any]:
    key = hashlib.sha256(raw).hexdigest()
    cached = _PARSED_YAML.get(key)
    if cached is not None:
        return cached
    try:
        value = yaml.load(raw.decode("utf-8"), Loader=_UniqueKeyLoader)
    except (UnicodeDecodeError, yaml.YAMLError) as exc:
        raise SecurityError("ERR-SCHEMA-VALIDATION-FAILED", f"Cannot parse {label}: {exc}") from exc
    if not isinstance(value, dict):
        raise SecurityError("ERR-SCHEMA-VALIDATION-FAILED", f"{label} must be a YAML mapping")
    _PARSED_YAML[key] = value
    return value


def _load_yaml(path: Path, label: str) -> dict[str, Any]:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise SecurityError("ERR-SCHEMA-VALIDATION-FAILED", f"Cannot parse {label}: {exc}") from exc
    return _parse_yaml_bytes(raw, label)


def _safe_relative_reference(value: Any) -> bool:
    """True when a declared owns/slot/output/template reference is a safe relative path-like value."""
    if not isinstance(value, str) or not value.strip():
        return False
    normalized = value.replace("\\", "/")
    if normalized.startswith("/") or ":" in normalized:
        return False
    return ".." not in PurePosixPath(normalized).parts


def _safe_write_pattern(value: Any) -> bool:
    """Ownership patterns may be descriptive, but must not be absolute or traverse."""
    if not isinstance(value, str):
        return True
    return not (value.startswith(("/", "\\")) or ".." in value or ":" in value)


def frame_invalid(file: Path | str, message: str, field: str | None = None) -> SchemaError:
    """ERR-FRAME-INVALID naming the file (and the field when there is one): one error per file (SPEC_10 S10.11)."""
    where = f"{file}" + (f" ({field})" if field else "")
    return SchemaError("ERR-FRAME-INVALID", f"{where}: {message}")


_BASE_CONTRACTS: dict[str, dict[str, Any]] = {}
_VALIDATED_MERGED_CONTRACTS: dict[tuple[str, str, str], dict[str, Any]] = {}


def is_router_index_contract(contract_path: Path) -> bool:
    """Return True when `contract_path` is a readable non-symlink YAML mapping with routing_tier == 'router_index'."""
    if contract_path.is_symlink() or not contract_path.is_file():
        return False
    try:
        parsed = _load_yaml(contract_path, str(contract_path))
    except SecurityError:
        return False
    return parsed.get("routing_tier") == "router_index"


def _deep_merge_dicts(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge dict keys, letting leaf descriptor values override base defaults."""
    merged: dict[str, Any] = dict(base)
    for key, value in override.items():
        existing = merged.get(key)
        if isinstance(value, dict) and isinstance(existing, dict):
            merged[key] = _deep_merge_dicts(existing, value)
        else:
            merged[key] = value
    return merged


def _unique_ordered(values: list[Any]) -> list[Any]:
    out: list[Any] = []
    seen: set[str] = set()
    for item in values:
        marker = json.dumps(item, sort_keys=True, ensure_ascii=False) if isinstance(item, (dict, list)) else str(item)
        if marker not in seen:
            seen.add(marker)
            out.append(item)
    return out


def _merge_skill_contract(base: dict[str, Any], leaf: dict[str, Any], schema: dict[str, Any]) -> dict[str, Any]:
    """Follow agent skills deep_merge_contract. Project only base policy, never filter leaf fields."""
    properties = schema["properties"]
    inherited = {key: value for key, value in base.items() if key in properties}
    for key, value in inherited.items():
        rule = properties[key]
        if isinstance(value, dict) and rule.get("additionalProperties") is False and "properties" in rule:
            inherited[key] = {k: v for k, v in value.items() if k in rule["properties"]}
    merged = _deep_merge_dicts(inherited, leaf)
    for key in properties:
        target = key.removeprefix("base_")
        if target == key or target not in properties:
            continue
        base_items = inherited.get(key, [])
        leaf_items = leaf.get(target, [])
        if isinstance(base_items, list) and isinstance(leaf_items, list):
            merged[target] = _unique_ordered([*base_items, *leaf_items])
            if key not in leaf:
                merged.pop(key, None)
    return merged


def _infer_slot_kind(slot: dict[str, Any]) -> str:
    explicit = slot.get("kind")
    if isinstance(explicit, str) and explicit:
        return explicit
    path = str(slot.get("path") or "").replace("\\", "/")
    if path == "README.md" or path.endswith("/README.md"):
        return "structural"
    if path == "source-map.yml" or path.endswith("/source-map.yml"):
        return "graph"
    if path.endswith("/"):
        return "folder"
    return "content"


def _resolve_owns_root(owns_root: str, skill_id: str) -> str:
    if "{module}" in owns_root and skill_id:
        return owns_root.replace("{module}", skill_id)
    return owns_root


def normalize_template_2_2(template: dict[str, Any], *, skill_id: str | None = None) -> dict[str, Any]:
    """Normalize Contract 2.2 workspace-template fields to the canonical runtime projection shape."""
    out = dict(template)
    resolved_skill = str(skill_id or out.get("skill") or "")
    raw_owns_root = str(out.get("owns_root") or "")
    if raw_owns_root:
        out["owns_root"] = _resolve_owns_root(raw_owns_root, resolved_skill)
    if not out.get("archetype"):
        omr = out.get("output_module_resolution")
        if isinstance(omr, dict) and isinstance(omr.get("archetype"), str) and omr.get("archetype"):
            out["archetype"] = omr["archetype"]
    gate_checks = [
        f"{g['gate']}: {g['check']}" if g.get("gate") else str(g["check"])
        for g in (out.get("checklist_gates") or [])
        if isinstance(g, dict) and str(g.get("check") or "").strip()
    ]
    from architect_framework.domain.frame_constants import NON_PROSE_SLOT_KINDS  # noqa: PLC0415

    norm_slots: list[dict[str, Any]] = []
    for raw_slot in out.get("slots") or []:
        if not isinstance(raw_slot, dict):
            continue
        slot = dict(raw_slot)
        if slot.get("obligation") == "required":
            slot["obligation"] = "mandatory"
        slot["kind"] = _infer_slot_kind(slot)
        if gate_checks and slot["kind"] not in NON_PROSE_SLOT_KINDS and not slot.get("checklist"):
            slot["checklist"] = list(gate_checks)
        norm_slots.append(slot)
    out["slots"] = norm_slots
    norm_modules: list[dict[str, Any]] = []
    for raw_mod in out.get("output_modules") or []:
        if not isinstance(raw_mod, dict):
            continue
        mod = dict(raw_mod)
        if mod.get("obligation") == "required":
            mod["obligation"] = "mandatory"
        mod["kind"] = _infer_slot_kind(mod)
        if gate_checks and mod["kind"] not in NON_PROSE_SLOT_KINDS and not mod.get("checklist"):
            mod["checklist"] = list(gate_checks)
        norm_modules.append(mod)
    if "output_modules" in out:
        out["output_modules"] = norm_modules
    return out


def normalize_contract_2_2(
    contract: dict[str, Any],
    template: dict[str, Any] | None = None,
    *,
    skill_id: str | None = None,
) -> dict[str, Any]:
    """Normalize Contract 2.2 skill-contract fields 1-to-1 for runtime selection, solver, and deriver."""
    out = dict(contract)
    resolved_skill = str(skill_id or out.get("skill") or "")

    # 1. negative_triggers + base_anti_triggers + anti_triggers -> anti_triggers
    anti = [
        *[str(x) for x in (out.get("anti_triggers") or []) if x is not None],
        *[str(x) for x in (out.get("base_anti_triggers") or []) if x is not None],
        *[str(x) for x in (out.get("negative_triggers") or []) if x is not None],
    ]
    out["anti_triggers"] = _unique_ordered(anti)

    # 2. inputs[] -> required_inputs / optional_inputs
    req_in: list[str] = [str(x) for x in (out.get("required_inputs") or []) if x is not None]
    opt_in: list[str] = [str(x) for x in (out.get("optional_inputs") or []) if x is not None]
    for item in out.get("inputs") or []:
        if isinstance(item, dict) and item.get("name"):
            name = str(item["name"])
            if item.get("required") is True:
                req_in.append(name)
            else:
                opt_in.append(name)
    out["required_inputs"] = _unique_ordered(req_in)
    out["optional_inputs"] = _unique_ordered(opt_in)

    # 3. skill_blocking_conditions + base_blocking_conditions -> blocking_conditions
    blocking = [
        *[x for x in (out.get("blocking_conditions") or []) if x is not None],
        *[x for x in (out.get("base_blocking_conditions") or []) if x is not None],
        *[x for x in (out.get("skill_blocking_conditions") or []) if x is not None],
    ]
    out["blocking_conditions"] = _unique_ordered(blocking)

    # 4. Inherit base lists if leaf omitted legacy keys
    for legacy_key, base_key in (
        ("forbidden_inputs", "base_forbidden_inputs"),
        ("read_only", "base_read_only"),
        ("forbidden_writes", "base_forbidden_writes"),
        ("completion_evidence", "base_completion_evidence"),
    ):
        merged_vals = [
            *[x for x in (out.get(legacy_key) or []) if x is not None],
            *[x for x in (out.get(base_key) or []) if x is not None],
        ]
        out[legacy_key] = _unique_ordered(merged_vals)

    # 5. Normalize domain owns / required_outputs against normalized owns_root (without {module})
    if template is not None:
        raw_owns_root = str(template.get("owns_root") or "")
        norm_owns_root = _resolve_owns_root(raw_owns_root, resolved_skill)
        owns_list = [str(x) for x in (out.get("owns") or []) if isinstance(x, str)]
        if norm_owns_root:
            normalized_owns = [norm_owns_root]
            for pat in owns_list:
                rewritten = _resolve_owns_root(pat, resolved_skill)
                if rewritten not in normalized_owns:
                    normalized_owns.append(rewritten)
            out["owns"] = normalized_owns
        norm_outputs: list[dict[str, Any]] = []
        prefix = norm_owns_root.rstrip("/")
        for raw_output in out.get("required_outputs") or []:
            if not isinstance(raw_output, dict):
                continue
            item = dict(raw_output)
            rel_path = str(item.get("path") or "")
            from architect_framework.application.workspace_layout import default_document_prefix  # noqa: PLC0415

            out_prefix = default_document_prefix()
            if rel_path and prefix and not rel_path.startswith(out_prefix):
                item["path"] = f"{prefix}/{rel_path.lstrip('/')}"
            norm_outputs.append(item)
        out["required_outputs"] = norm_outputs

    return out


class FrameDescriptorLoader:
    """Loads, base-merges, validates, and normalizes the Contract 2.2 descriptors of one frame leaf.

    Supports both `{domains,tasks}/<group>/<leaf>` and `packs/<pack>/{domains,tasks}/<leaf>`.
    A domain leaf needs `skill-contract.yml` and `workspace-template.yml`; a task leaf needs
    `skill-contract.yml` and must not have a template.
    """

    def __init__(self, frame_dir: Path | str, plugin_root: Path | str | None = None) -> None:
        self.frame_dir = Path(frame_dir).resolve()
        parent_name = self.frame_dir.parent.name
        grandparent_name = self.frame_dir.parent.parent.name
        great_grandparent_name = self.frame_dir.parent.parent.parent.name
        if parent_name in LEAF_KIND_BY_FOLDER and great_grandparent_name == "packs":
            self.kind = LEAF_KIND_BY_FOLDER[parent_name]
            self.is_pack_layout = True
            self.pack_name = grandparent_name
            self.group = grandparent_name
            self.root_dir: Path | None = self.frame_dir.parent.parent.parent.parent
        else:
            self.kind = LEAF_KIND_BY_FOLDER.get(grandparent_name)
            self.is_pack_layout = False
            self.pack_name = ""
            self.group = parent_name
            self.root_dir = self.frame_dir.parent.parent.parent if self.kind else None
        self.plugin_root = (
            Path(plugin_root).resolve()
            if plugin_root is not None
            else next((p for p in (self.frame_dir, *self.frame_dir.parents) if (p / "contracts" / "schemas" / SCHEMA_FILES[CONTRACT_FILE]).is_file()), None)
        )

    def _schema_bytes(self, filename: str) -> tuple[str, bytes]:
        # Only select a packaged upstream schema when the root identifies this exact revision.
        # No validator is ever compiled from a skill root's own schema bytes.
        if self.root_dir is not None:
            name = Path(filename).stem + ".schema.json"
            declared = self.root_dir / "_shared" / "schemas" / name
            if declared.is_file() and not declared.is_symlink():
                trusted = Path(__file__).with_name(name).read_bytes()
                if declared.read_bytes().replace(b"\r\n", b"\n") == trusted.replace(b"\r\n", b"\n"):
                    return name, trusted
        schema_path = self.plugin_root / "contracts" / "schemas" / SCHEMA_FILES[filename]  # type: ignore[operator]
        if not schema_path.is_file() or schema_path.is_symlink():
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Frame descriptor schema missing: {schema_path}")
        return SCHEMA_FILES[filename], schema_path.read_bytes()

    def _base_contract(self, rel_extends: Any) -> tuple[str, dict[str, Any]]:
        rel = str(rel_extends or "_shared/contracts/base-skill-contract.yml").strip()
        if not _safe_relative_reference(rel):
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Unsafe base-contract extends reference: {rel!r}")
        candidates: list[Path] = []
        if self.root_dir is not None:
            candidates.append(self.root_dir / rel)
        for parent in self.frame_dir.parents:
            cand = parent / rel
            if cand.is_file() and not cand.is_symlink():
                candidates.append(cand)
                break
        if self.plugin_root is not None:
            candidates.append(self.plugin_root / EXPORTED_SKILLS_ROOT / rel)
        for cand in candidates:
            if cand.is_symlink():
                raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Base contract must not be a symlink: {cand}")
            if cand.is_file():
                raw = cand.read_bytes()
                sha = hashlib.sha256(raw).hexdigest()
                cached = _BASE_CONTRACTS.get(sha)
                if cached is None:
                    cached = _parse_yaml_bytes(raw, str(cand))
                    _BASE_CONTRACTS[sha] = cached
                return sha, cached
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Base skill contract missing: {rel}")

    def _parse(self, filename: str) -> dict[str, Any]:
        path = self.frame_dir / filename
        if path.is_symlink() or not path.is_file():
            raise frame_invalid(path, "the descriptor is missing or is a link")
        raw = path.read_bytes()
        raw_sha = hashlib.sha256(raw).hexdigest()
        schema_name, schema_bytes = self._schema_bytes(filename)
        schema_sha = hashlib.sha256(schema_bytes).hexdigest()

        try:
            raw_doc = _parse_yaml_bytes(raw, str(path))
        except SecurityError as exc:
            raise frame_invalid(path, getattr(exc, "message", str(exc)), "yaml") from exc

        if filename == CONTRACT_FILE:
            if raw_doc.get("routing_tier") == "router_index":
                raise frame_invalid(path, "router_index entries are navigation routers, not runtime leaf descriptors", "routing_tier")
            upstream = schema_name != SCHEMA_FILES[filename]
            if upstream and not {"schema_version", "contract_version"} <= raw_doc.keys():
                raise frame_invalid(path, "missing schema_version or contract_version")
            if not upstream and (raw_doc.get("schema_version") != "2026.11" or raw_doc.get("contract_version") != "2.2"):
                raise SecurityError(
                    "ERR-SCHEMA-VALIDATION-FAILED",
                    f"Frame descriptor {path} violates Contract 2.2 (expected schema_version '2026.11' and contract_version '2.2', got {raw_doc.get('schema_version')!r} / {raw_doc.get('contract_version')!r})",
                )
            base_sha, base_doc = self._base_contract(raw_doc.get("extends"))
            cache_key = (raw_sha, base_sha, schema_sha)
            parsed = _VALIDATED_MERGED_CONTRACTS.get(cache_key)
            if parsed is None:
                validator = _validator_for(schema_bytes, schema_name)
                merged = _merge_skill_contract(base_doc, raw_doc, validator.schema) if upstream else _deep_merge_dicts(base_doc, raw_doc)
                try:
                    validator.validate(merged)
                except jsonschema.ValidationError as exc:
                    raise SecurityError("ERR-SCHEMA-VALIDATION-FAILED", f"Frame descriptor {path} violates {schema_name} at {exc.json_path}: {exc.message}") from exc
                _VALIDATED_MERGED_CONTRACTS[cache_key] = merged
                parsed = merged
            return {"parsed": dict(parsed), "sha256": raw_sha, "schema": schema_name}

        cache_key = (raw_sha, schema_sha)
        parsed = _DESCRIPTORS.get(cache_key)
        if parsed is None:
            if raw_doc.get("schema_version") != "2026.11":
                raise SecurityError(
                    "ERR-SCHEMA-VALIDATION-FAILED",
                    f"Frame descriptor {path} violates Contract 2.2 (expected schema_version '2026.11', got {raw_doc.get('schema_version')!r})",
                )
            try:
                _validator_for(schema_bytes, schema_name).validate(raw_doc)
            except jsonschema.ValidationError as exc:
                raise SecurityError("ERR-SCHEMA-VALIDATION-FAILED", f"Frame descriptor {path} violates {schema_name} at {exc.json_path}: {exc.message}") from exc
            _DESCRIPTORS[cache_key] = raw_doc
            parsed = raw_doc
        return {"parsed": dict(parsed), "sha256": raw_sha, "schema": schema_name}

    def load_descriptors(self) -> dict[str, Any]:
        if self.plugin_root is None:
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "Frame schemas cannot be resolved from the frame directory")
        if self.kind is None:
            raise frame_invalid(self.frame_dir, "the leaf is not under a domains/ or tasks/ folder")
        results: dict[str, Any] = {CONTRACT_FILE: self._parse(CONTRACT_FILE)}
        contract = results[CONTRACT_FILE]["parsed"]
        if self.is_pack_layout:
            group_key = "cluster_id" if self.kind == "domain" else "family_id"
            if isinstance(contract.get(group_key), str) and contract.get(group_key):
                self.group = str(contract[group_key])
        template_path = self.frame_dir / TEMPLATE_FILE
        if self.kind == "task":
            if template_path.exists():
                raise frame_invalid(template_path, "a task leaf must not have a workspace-template.yml (its pages come from required_outputs)")
            self._check_identity(results)
            results[CONTRACT_FILE]["parsed"] = normalize_contract_2_2(contract, None, skill_id=self.frame_dir.name)
            return results

        if not template_path.exists():
            raise frame_invalid(template_path, "a domain leaf needs a workspace-template.yml")
        results[TEMPLATE_FILE] = self._parse(TEMPLATE_FILE)
        if "workspace" in results[TEMPLATE_FILE]["parsed"]:
            raise frame_invalid(template_path, "a domain leaf declares slots, not a no-layout workspace mapping", "workspace")
        self._check_identity(results)
        raw_template = results[TEMPLATE_FILE]["parsed"]
        results[CONTRACT_FILE]["parsed"] = normalize_contract_2_2(contract, raw_template, skill_id=self.frame_dir.name)
        results[TEMPLATE_FILE]["parsed"] = normalize_template_2_2(raw_template, skill_id=self.frame_dir.name)
        return results

    def _check_identity(self, results: dict[str, Any]) -> None:
        """The folder path is the authority: skill, cluster_id, family_id, cluster and owns_root must agree with it."""
        contract = results[CONTRACT_FILE]["parsed"]
        contract_path = self.frame_dir / CONTRACT_FILE
        if contract.get("skill") != self.frame_dir.name:
            raise frame_invalid(contract_path, f"skill {contract.get('skill')!r} does not match the folder {self.frame_dir.name!r}", "skill")
        if contract.get("kind") not in (None, self.kind):
            raise frame_invalid(contract_path, f"kind {contract.get('kind')!r} does not match the folder kind {self.kind!r}", "kind")
        if not self.is_pack_layout:
            if self.kind == "domain" and contract.get("cluster_id") not in (None, self.group):
                raise frame_invalid(contract_path, f"cluster_id {contract.get('cluster_id')!r} does not match the domain folder {self.group!r}", "cluster_id")
            if self.kind == "task" and contract.get("family_id") not in (None, self.group):
                raise frame_invalid(contract_path, f"family_id {contract.get('family_id')!r} does not match the family folder {self.group!r}", "family_id")
        if self.kind == "domain":
            template = results[TEMPLATE_FILE]["parsed"]
            template_path = self.frame_dir / TEMPLATE_FILE
            if template.get("skill") not in (None, self.frame_dir.name):
                raise frame_invalid(template_path, f"skill {template.get('skill')!r} does not match the folder {self.frame_dir.name!r}", "skill")
            expected_cluster = contract.get("cluster_id") if self.is_pack_layout else self.group
            if template.get("cluster") not in (None, expected_cluster):
                raise frame_invalid(template_path, f"cluster {template.get('cluster')!r} does not match expected domain cluster {expected_cluster!r}", "cluster")
            owns_root = template.get("owns_root")
            if not self.is_pack_layout:
                from architect_framework.application.workspace_layout import domains_band_prefix  # noqa: PLC0415

                dom_prefix = domains_band_prefix()
                expected_leaf = f"{dom_prefix}{self.group}/{{submodule}}/{self.frame_dir.name}/"
                expected_module = f"{dom_prefix}{self.group}/{{submodule}}/{{module}}/"
                if owns_root not in (None, expected_leaf, expected_module):
                    raise frame_invalid(template_path, f"owns_root {owns_root!r} must be {expected_leaf!r} or {expected_module!r}", "owns_root")
            if owns_root and owns_root not in (contract.get("owns") or []):
                raise frame_invalid(template_path, f"owns_root {owns_root!r} is missing from skill-contract.yml owns", "owns_root")
