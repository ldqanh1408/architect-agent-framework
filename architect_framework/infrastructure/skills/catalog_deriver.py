"""Run-time deriver: merged skill leaves + the document tree + the page classes -> the derived catalog (SPEC_10 S10.6, S10.7, S10.11; task P04-06).

Reads only `document-tree.yml`, `page-classes.yml` and the YAML descriptors of the leaves of every valid root. It never reads package files, the reference
document or a list of domain, archetype or task names. Output is deterministic (sorted keys, LF, no timestamps) and is written once per digest, atomically.
A derivation exception is `ERR-CATALOG-DERIVATION-FAILED` and nothing is written. A leaf that fails a leaf rule is listed in `manifest.json rejected[]`.
"""

from __future__ import annotations

from collections import Counter
import copy
import hashlib
import json
import os
import re
import shutil
import tempfile
import threading
from pathlib import Path
from typing import Any

import yaml

from architect_framework.domain.conditions import (
    ConditionError,
    EvidenceVocabulary,
    extract_evidence_kinds,
    validate_condition_against,
)
from architect_framework.domain.errors import SchemaError, SecurityError
from architect_framework.domain.frame_constants import LEVELS, NON_PROSE_SLOT_KINDS, UNIVERSAL_INPUTS
from architect_framework.infrastructure.skills.frame_catalog_io import FrameDescriptorLoader
from architect_framework.infrastructure.skills.frame_merge import merge
from architect_framework.infrastructure.skills.skill_roots import SkillRoot

DERIVER_VERSION = "1"
FILES = ("manifest.json", "catalog.json", "skeleton.json", "inputs.json", "outputs.json")
_YAML_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
_DYNAMIC_CACHE_LOCK = threading.Lock()
_DYNAMIC_CONTRACT_CACHE: dict[tuple[str, str, str], tuple[tuple[int, int, int], dict[str, Any]]] = {}


def _default_output_prefix() -> str:
    wl_path = Path(__file__).resolve().parents[3] / "contracts" / "workspace-layout.yml"
    wl = yaml.load(wl_path.read_text(encoding="utf-8"), Loader=_YAML_LOADER) or {}
    return str(wl["document_roots"][0]).strip("/") + "/"


ARCHITECTURE_ROOT = _default_output_prefix()


def failed(message: str) -> SchemaError:
    return SchemaError("ERR-CATALOG-DERIVATION-FAILED", message)


def _read_yaml(path: Path) -> Any:
    try:
        return yaml.load(path.read_text(encoding="utf-8"), Loader=_YAML_LOADER)
    except (OSError, yaml.YAMLError) as exc:
        raise failed(f"{path}: {exc}") from exc


def title_of(folder: str) -> str:
    """`11_game_architecture` -> `Game Architecture`: the folder slug without its number, title-cased."""
    return re.sub(r"^\d+[_-]", "", folder).replace("_", " ").replace("-", " ").title()


def _number_of(folder: str) -> int:
    found = re.match(r"^(\d+)", folder)
    return int(found.group(1)) if found else 10**6


def _declared_evidence() -> frozenset[str]:
    from architect_framework.application.evidence_vocabulary import DECLARED_EVIDENCE  # noqa: PLC0415

    return DECLARED_EVIDENCE


def _check_when(where: str, text: Any, allowed: frozenset[str] | EvidenceVocabulary | None = None) -> None:
    try:
        if allowed is not None:
            validate_condition_against(str(text), allowed)
        else:
            validate_condition_against(str(text), _declared_evidence())
    except ConditionError as exc:
        raise failed(f"{where}: invalid condition ({exc})") from exc


def _base_skill_contract_page_classes(shared_dirs: list[Path]) -> set[str]:
    """Read `output_contract_standard.page_class_enum` from active `_shared/contracts/base-skill-contract.yml` files."""
    classes: set[str] = set()
    for shared_dir in shared_dirs:
        bsc = shared_dir / "contracts" / "base-skill-contract.yml"
        if not bsc.is_file():
            continue
        doc = _read_yaml(bsc)
        if isinstance(doc, dict):
            enum = (doc.get("output_contract_standard") or {}).get("page_class_enum")
            if isinstance(enum, list):
                classes |= {str(item) for item in enum if item}
    return classes


def _extract_vocabulary(
    tree: dict[str, Any],
    page_classes: dict[str, Any],
    leaves: list[dict[str, Any]],
) -> EvidenceVocabulary:
    """Compare references in the active catalog with independent vocabulary declarations."""
    tree_exprs: list[str] = []
    for band in tree.get("bands") or []:
        for slot in band.get("slots") or []:
            if isinstance(slot, dict) and slot.get("when") is not None:
                tree_exprs.append(str(slot["when"]))
    for slot in tree.get("module_slots") or []:
        if isinstance(slot, dict) and slot.get("when") is not None:
            tree_exprs.append(str(slot["when"]))

    form_exprs: list[str] = []
    for cdata in (page_classes.get("page_classes") or {}).values():
        if not isinstance(cdata, dict):
            continue
        for fdata in (cdata.get("forms") or {}).values():
            if isinstance(fdata, dict) and fdata.get("when") is not None:
                form_exprs.append(str(fdata["when"]))

    skill_exprs: list[str] = []
    for leaf in leaves:
        contract = leaf.get("contract") or {}
        template = leaf.get("template") or {}
        for section in ("slots", "output_modules"):
            for item in template.get(section) or []:
                if isinstance(item, dict) and item.get("when") is not None:
                    skill_exprs.append(str(item["when"]))
        for item in contract.get("interactions") or []:
            if isinstance(item, dict) and item.get("when") is not None:
                skill_exprs.append(str(item["when"]))

    from architect_framework.application.evidence_vocabulary import derive_evidence_vocabulary  # noqa: PLC0415

    emitted, derived = derive_evidence_vocabulary(tree, page_classes)
    return EvidenceVocabulary(
        declared=emitted | derived,
        tree=extract_evidence_kinds(tree_exprs),
        forms=extract_evidence_kinds(form_exprs),
        skills=extract_evidence_kinds(skill_exprs),
    )


def _validate_tree_dict(
    tree: dict[str, Any],
    schema_file: Path,
    label: str,
    *,
    check_vocabulary: bool = True,
) -> dict[str, Any]:
    """Validate a document-tree mapping against its schema, wave refs, duplicate IDs, and `when` predicates."""
    try:
        import jsonschema  # noqa: PLC0415  # justified: only the deriver needs it

        problems = sorted(
            jsonschema.Draft202012Validator(json.loads(schema_file.read_text(encoding="utf-8"))).iter_errors(tree),
            key=lambda e: list(map(str, e.path)),
        )
    except (OSError, ValueError) as exc:
        raise failed(f"{schema_file}: {exc}") from exc
    if problems:
        first = problems[0]
        raise failed(f"{label} ({'/'.join(map(str, first.path)) or 'root'}): {first.message}")
    waves = {w["id"] for w in tree["waves"]}
    if tree["domain_wave"] not in waves:
        raise failed(f"{label} (domain_wave): {tree['domain_wave']!r} is not a declared wave")
    seen: set[str] = set()
    for band in tree["bands"]:
        for slot in band["slots"]:
            if slot["id"] in seen:
                raise failed(f"{label}: slot id {slot['id']} appears twice")
            seen.add(slot["id"])
            if slot["wave"] not in waves:
                raise failed(f"{label} ({slot['id']}): wave {slot['wave']!r} is not declared")
            if check_vocabulary:
                _check_when(f"{label} ({slot['id']})", slot["when"])
            else:
                try:
                    extract_evidence_kinds([str(slot["when"])])
                except ConditionError as exc:
                    raise failed(f"{label} ({slot['id']}): invalid condition ({exc})") from exc
    for slot in tree.get("module_slots") or []:
        if check_vocabulary:
            _check_when(f"{label} (module slot {slot['id']})", slot["when"])
        else:
            try:
                extract_evidence_kinds([str(slot["when"])])
            except ConditionError as exc:
                raise failed(f"{label} (module slot {slot['id']}): invalid condition ({exc})") from exc
    return dict(tree)


def load_tree(tree_path: Path, schema_path: Path | None = None) -> dict[str, Any]:
    """The tree, checked against its schema, every `when` parsed and every wave known; any fault stops the derivation."""
    tree = _read_yaml(tree_path)
    schema_file = schema_path or tree_path.parent / "schemas" / "document-tree.schema.json"
    return _validate_tree_dict(tree, schema_file, str(tree_path), check_vocabulary=True)


def _base_skill_contract_waves(shared_dirs: list[Path]) -> tuple[list[dict[str, str]], str]:
    """Read `document_tree_waves` (`waves`, `domain_wave`) from active `_shared/contracts/base-skill-contract.yml`."""
    for shared_dir in shared_dirs:
        bsc = shared_dir / "contracts" / "base-skill-contract.yml"
        if not bsc.is_file():
            continue
        doc = _read_yaml(bsc)
        if not isinstance(doc, dict):
            continue
        cfg = doc.get("document_tree_waves")
        if isinstance(cfg, dict) and isinstance(cfg.get("waves"), list) and cfg.get("domain_wave"):
            waves = [{"id": str(w["id"]), "name": str(w["name"])} for w in cfg["waves"] if isinstance(w, dict)]
            return waves, str(cfg["domain_wave"])
    raise failed("active _shared/contracts/base-skill-contract.yml files do not declare 'document_tree_waves'")


def assemble_document_tree(
    leaves: list[dict[str, Any]],
    shared_dirs: list[Path],
    schema_path: Path,
) -> dict[str, Any]:
    """Assemble the global document tree by merging `document_tree_slots` declared across individual skill contracts."""
    waves, domain_wave = _base_skill_contract_waves(shared_dirs)
    slots_by_band: dict[str, list[dict[str, Any]]] = {}
    domain_bands: set[str] = set()
    seen_ids: set[str] = set()
    level_rank = {lvl: idx for idx, lvl in enumerate(LEVELS)}

    for leaf in leaves:
        contract = leaf.get("contract") or {}
        template = leaf.get("template") or {}
        owns_root = str(template.get("owns_root") or "").removeprefix("<output_root>/").lstrip("/")
        if owns_root.startswith(ARCHITECTURE_ROOT):
            rel_root = owns_root[len(ARCHITECTURE_ROOT) :]
            if "/" in rel_root:
                domain_bands.add(rel_root.split("/", 1)[0])
        for raw_slot in contract.get("document_tree_slots") or ():
            if not isinstance(raw_slot, dict):
                continue
            band_id = str(raw_slot.get("band") or "").strip("/")
            slot_id = str(raw_slot.get("id") or "")
            if not band_id or not slot_id:
                raise failed(f"{leaf.get('key', '<skill>')}: document_tree_slots entry missing 'id' or 'band'")
            if slot_id in seen_ids:
                raise failed(f"skill-assembled document-tree: slot id {slot_id} declared by multiple skills")
            seen_ids.add(slot_id)
            slot = {k: v for k, v in raw_slot.items() if k != "band"}
            slots_by_band.setdefault(band_id, []).append(slot)

    if not slots_by_band:
        raise failed("no active skill contract declares any 'document_tree_slots'")

    ordered_band_ids = sorted(slots_by_band, key=lambda b: (0 if b == "root" else 1, b))
    bands: list[dict[str, Any]] = []
    for band_id in ordered_band_ids:
        band_slots = sorted(slots_by_band[band_id], key=lambda s: (str(s.get("path", "")), str(s.get("id", ""))))
        min_rank = min(level_rank.get(str(s.get("from_level", "standard")), 0) for s in band_slots)
        band_entry: dict[str, Any] = {
            "id": band_id,
            "path": "" if band_id == "root" else f"{band_id}/",
            "from_level": LEVELS[min_rank],
            "slots": band_slots,
        }
        if band_id in domain_bands:
            band_entry["domains_from_frames"] = True
        bands.append(band_entry)

    tree = {
        "schema_version": "aaf-document-tree/v1",
        "waves": waves,
        "domain_wave": domain_wave,
        "bands": bands,
    }
    return _validate_tree_dict(tree, schema_path, "skill-assembled document-tree", check_vocabulary=False)


def _skill_root_stamp(root: Path) -> tuple[int, int, int]:
    count = 0
    max_mtime = 0
    total_size = 0
    bsc = root / "_shared" / "contracts" / "base-skill-contract.yml"
    if bsc.is_file():
        st = bsc.stat()
        count += 1
        max_mtime = max(max_mtime, st.st_mtime_ns)
        total_size += st.st_size
    assets_dir = root / "_shared" / "assets"
    if assets_dir.is_dir():
        for p in assets_dir.glob("output-template-*.md"):
            st = p.stat()
            count += 1
            max_mtime = max(max_mtime, st.st_mtime_ns)
            total_size += st.st_size
    for kind_dir in ("domains", "tasks"):
        base = root / kind_dir
        if not base.is_dir():
            continue
        for pat in ("*/*/skill-contract.yml", "*/*/workspace-template.yml"):
            for p in base.glob(pat):
                st = p.stat()
                count += 1
                max_mtime = max(max_mtime, st.st_mtime_ns)
                total_size += st.st_size
    return (count, max_mtime, total_size)


def _scan_root_leaves(root: Path) -> tuple[list[dict[str, Any]], list[Path]]:
    leaves: list[dict[str, Any]] = []
    for kind_dir in ("domains", "tasks"):
        base = root / kind_dir
        if not base.is_dir():
            continue
        for sc_path in sorted(base.glob("*/*/skill-contract.yml")):
            contract = _read_yaml(sc_path)
            if not isinstance(contract, dict):
                continue
            wt_path = sc_path.parent / "workspace-template.yml"
            template = _read_yaml(wt_path) if wt_path.is_file() else None
            leaves.append(
                {
                    "key": sc_path.parent.relative_to(root).as_posix(),
                    "contract": contract,
                    "template": template if isinstance(template, dict) else None,
                }
            )
    shared_dirs = [root / "_shared"] if (root / "_shared").is_dir() else []
    return leaves, shared_dirs


_ASSEMBLE_DOCUMENT_TREE_IMPL = assemble_document_tree


def assemble_document_tree_from_root(skill_root: Path | str, schema_path: Path | str) -> dict[str, Any]:
    """Scan a skill root directory and assemble its global document tree directly from individual skill contracts."""
    root = Path(skill_root).resolve()
    schema = Path(schema_path).resolve()
    if not root.is_dir():
        raise failed(f"skill root directory not found: {root}")
    stamp = _skill_root_stamp(root)
    cache_key = ("document-tree", str(root), str(schema))
    with _DYNAMIC_CACHE_LOCK:
        hit = _DYNAMIC_CONTRACT_CACHE.get(cache_key)
        if hit and hit[0] == stamp:
            return copy.deepcopy(hit[1])
    leaves, shared_dirs = _scan_root_leaves(root)
    tree = _ASSEMBLE_DOCUMENT_TREE_IMPL(leaves, shared_dirs, schema)
    with _DYNAMIC_CACHE_LOCK:
        _DYNAMIC_CONTRACT_CACHE[cache_key] = (stamp, tree)
    return copy.deepcopy(tree)


def assemble_page_classes(
    leaves: list[dict[str, Any]],
    shared_dirs: list[Path],
    schema_path: Path,
) -> dict[str, Any]:
    """Assemble the page-classes catalog by inferring class->template bindings from skills & assets plus shared form profiles."""
    # 1. Collect class -> template counts from individual skill workspace-template.yml & skill-contract.yml descriptors
    slot_templates: dict[str, Counter[str]] = {}
    for leaf in leaves:
        contract = leaf.get("contract") or {}
        template = leaf.get("template") or {}
        for section in ("slots", "output_modules"):
            for item in template.get(section) or ():
                if isinstance(item, dict) and item.get("page_class") and item.get("template"):
                    slot_templates.setdefault(str(item["page_class"]), Counter())[Path(str(item["template"])).name] += 1
        for section in ("required_outputs", "document_tree_slots"):
            for item in contract.get(section) or ():
                if isinstance(item, dict) and item.get("page_class") and item.get("template"):
                    slot_templates.setdefault(str(item["page_class"]), Counter())[Path(str(item["template"])).name] += 1

    # 2. Discover bundled output-template-*.md assets & shared page_class_profiles
    available_assets: set[str] = set()
    profiles: dict[str, dict[str, Any]] = {}
    for shared_dir in shared_dirs:
        assets_dir = shared_dir / "assets"
        if assets_dir.is_dir():
            available_assets |= {p.name for p in assets_dir.glob("output-template-*.md")}
        bsc = shared_dir / "contracts" / "base-skill-contract.yml"
        if not bsc.is_file():
            continue
        doc = _read_yaml(bsc)
        if not isinstance(doc, dict):
            continue
        raw_profiles = (doc.get("output_contract_standard") or {}).get("page_class_profiles")
        if isinstance(raw_profiles, dict):
            for cid, spec in raw_profiles.items():
                if isinstance(spec, dict) and str(cid) not in profiles:
                    profiles[str(cid)] = copy.deepcopy(spec)

    if not profiles and not slot_templates:
        raise failed("active skill contracts and base-skill-contract.yml declare no page classes")

    # 3. Merge skill-inferred templates + asset-backed templates with shared profiles
    assembled_classes: dict[str, dict[str, Any]] = {}
    all_class_ids = list(profiles.keys()) + [cid for cid in sorted(slot_templates) if cid not in profiles]
    for cid in all_class_ids:
        entry = copy.deepcopy(profiles.get(cid) or {})
        if not entry.get("template"):
            kebab = f"output-template-{cid.replace('_', '-')}.md"
            if kebab in available_assets:
                entry["template"] = kebab
            elif cid in slot_templates:
                entry["template"] = slot_templates[cid].most_common(1)[0][0]
            else:
                entry["template"] = kebab
        if not entry.get("base_class"):
            entry["base_class"] = "overview"
        assembled_classes[cid] = entry

    doc_out: dict[str, Any] = {
        "schema_version": "aaf-page-classes/v1.0",
        "description": "Skill-assembled page class catalog inferred from exported_skills contracts, templates, and form profiles.",
        "page_classes": assembled_classes,
    }
    try:
        import jsonschema  # noqa: PLC0415

        problems = sorted(
            jsonschema.Draft202012Validator(json.loads(schema_path.read_text(encoding="utf-8"))).iter_errors(doc_out),
            key=lambda e: list(map(str, e.path)),
        )
    except (OSError, ValueError) as exc:
        raise failed(f"{schema_path}: {exc}") from exc
    if problems:
        first = problems[0]
        raise failed(f"skill-assembled page-classes ({'/'.join(map(str, first.path)) or 'root'}): {first.message}")
    return doc_out


_ASSEMBLE_PAGE_CLASSES_IMPL = assemble_page_classes


def assemble_page_classes_from_root(skill_root: Path | str, schema_path: Path | str) -> dict[str, Any]:
    """Scan a skill root directory and assemble its page-classes catalog directly from individual skill contracts."""
    root = Path(skill_root).resolve()
    schema = Path(schema_path).resolve()
    if not root.is_dir():
        raise failed(f"skill root directory not found: {root}")
    stamp = _skill_root_stamp(root)
    cache_key = ("page-classes", str(root), str(schema))
    with _DYNAMIC_CACHE_LOCK:
        hit = _DYNAMIC_CONTRACT_CACHE.get(cache_key)
        if hit and hit[0] == stamp:
            return copy.deepcopy(hit[1])
    leaves, shared_dirs = _scan_root_leaves(root)
    catalog = _ASSEMBLE_PAGE_CLASSES_IMPL(leaves, shared_dirs, schema)
    with _DYNAMIC_CACHE_LOCK:
        _DYNAMIC_CONTRACT_CACHE[cache_key] = (stamp, catalog)
    return copy.deepcopy(catalog)


def _resolve_owner_token(raw_owner: Any) -> str:
    """Resolve `{stage*_default_owner}` tokens against `ROLE_TOKENS` from `domain.models.agent_roles`."""
    from architect_framework.domain.models.agent_roles import ROLE_TOKENS  # noqa: PLC0415

    val = str(raw_owner or "")
    for key, resolved in ROLE_TOKENS.items():
        val = val.replace("{" + str(key) + "}", str(resolved))
    return val


def _base_skill_contract_module_slots(shared_dirs: list[Path]) -> list[dict[str, Any]]:
    """Read canonical `module_slots` from active `_shared/contracts/base-skill-contract.yml` files."""
    slots: list[dict[str, Any]] = []
    seen: set[str] = set()
    for shared_dir in shared_dirs:
        bsc = shared_dir / "contracts" / "base-skill-contract.yml"
        if not bsc.is_file():
            continue
        doc = _read_yaml(bsc)
        if not isinstance(doc, dict):
            continue
        for raw_slot in doc.get("module_slots") or []:
            if not isinstance(raw_slot, dict):
                continue
            sid = str(raw_slot.get("id") or "")
            if sid and sid not in seen:
                seen.add(sid)
                _check_when(f"{bsc} (module slot {sid})", raw_slot.get("when", "always"))
                slots.append({**raw_slot, "owner": _resolve_owner_token(raw_slot.get("owner"))})
    return slots


def known_page_classes(
    tree: dict[str, Any],
    page_classes: dict[str, Any],
    shared_dirs: list[Path] | None = None,
) -> set[str]:
    """Classes from the tree, `page-classes.yml`, and active `base-skill-contract.yml` files."""
    classes = {s["page_class"] for b in tree["bands"] for s in b["slots"] if s.get("page_class")}
    classes |= {s["page_class"] for s in tree.get("module_slots") or [] if s.get("page_class")}
    mapping = page_classes.get("page_classes")
    if isinstance(mapping, dict):
        classes |= {str(k) for k in mapping}
    if shared_dirs:
        classes |= _base_skill_contract_page_classes(shared_dirs)
        classes |= {s["page_class"] for s in _base_skill_contract_module_slots(shared_dirs) if s.get("page_class")}
    return classes


def _leaf_checks(leaf: dict[str, Any], contract: dict[str, Any], template: dict[str, Any] | None, classes: set[str]) -> str | None:
    """A reason when the leaf must be rejected after merge (unknown page class, invalid condition, invalid interaction), else None."""
    pages = [*(contract.get("required_outputs") or []), *((template or {}).get("slots") or [])]
    for item in pages:
        name = item.get("page_class") if isinstance(item, dict) else None
        if name and name not in classes:
            return f"unknown page_class {name!r}"
    for item in ((template or {}).get("slots") or []) + ((template or {}).get("output_modules") or []):
        if not isinstance(item, dict):
            continue
        kind = item.get("kind", "")
        if kind not in NON_PROSE_SLOT_KINDS:
            if not item.get("template") and not item.get("page_class") and leaf.get("origin") == "bundled":
                return f"slot {item.get('path', '')!r} has neither template nor page_class (reason: template)"
        when = item.get("when")
        if when is not None:
            try:
                extract_evidence_kinds([str(when)])
            except ConditionError as exc:
                return f"slot {item.get('path', '')!r} condition {when!r} cannot be read ({exc})"
    for item in contract.get("interactions") or []:
        if isinstance(item, dict):
            itype = item.get("type")
            if itype not in ("CLARIFICATION", "SELECTION", "INFORMATION"):
                return f"interaction type {itype!r} is not allowed (CLARIFICATION, SELECTION, INFORMATION only)"
            when = item.get("when")
            if when is not None:
                try:
                    extract_evidence_kinds([str(when)])
                except ConditionError as exc:
                    return f"interaction condition {when!r} cannot be read ({exc})"
    return None


def _wave_conflicts(domains: dict[str, list[dict[str, Any]]]) -> dict[str, str]:
    """Cluster id -> reason for every domain whose leaves declare different waves."""
    bad: dict[str, str] = {}
    for cluster, leaves in domains.items():
        waves = {x["wave"] for x in leaves if x.get("wave")}
        if len(waves) > 1:
            bad[cluster] = "domain wave conflict: " + ", ".join(sorted(waves))
    return bad


def _json(value: Any) -> bytes:
    return (json.dumps(value, sort_keys=True, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _banded(tree: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for band in tree["bands"]:
        slots = [
            {**slot, "path": f"{band['path']}{slot['path']}", "band": band["id"], "owner": _resolve_owner_token(slot.get("owner"))}
            for slot in band["slots"]
        ]
        out.append({k: v for k, v in {"id": band["id"], "path": band["path"], "from_level": band["from_level"], "domains_from_frames": band.get("domains_from_frames"), "slots": slots}.items() if v is not None})
    return out


def derive(roots: list[SkillRoot], plugin_root: Path | str, tree_path: Path | str | None = None, page_classes_path: Path | str | None = None) -> dict[str, Any]:
    """`{catalog_digest, files{name: bytes}}`; raises ERR-CATALOG-DERIVATION-FAILED on any fault and writes nothing."""
    plugin = Path(plugin_root)
    tree_file = Path(tree_path) if tree_path else None
    schema_file = plugin / "contracts" / "schemas" / "document-tree.schema.json"
    pc_schema_file = plugin / "contracts" / "schemas" / "page-classes.schema.json"
    classes_file = Path(page_classes_path) if page_classes_path else None
    try:
        if not any(r.valid and r.origin == "bundled" for r in roots):
            raise failed("the bundled skill root is missing or invalid")
        merged = merge(roots, plugin)
        shared_dirs = [Path(r["path"]) / "_shared" for r in merged["roots"] if r["valid"]]
        rejected = []
        for row in merged["rejected"]:
            origin = row.get("origin_root", "")
            rel = row.get("rel_path", "")
            sid = row.get("skill_id")
            entry = {
                "path": rel,
                "code": row["code"],
                "reason": row["message"],
                "origin_root": origin,
            }
            if sid:
                entry["skill_id"] = str(sid)
            rejected.append(entry)
        parsed_leaves: list[dict[str, Any]] = []
        for leaf in merged["leaves"]:
            base = Path(leaf["path"])
            try:
                descriptors = FrameDescriptorLoader(base, plugin).load_descriptors()
            except (SchemaError, SecurityError) as exc:
                rej_row = {
                    "path": str(base),
                    "code": getattr(exc, "code", "ERR-FRAME-INVALID"),
                    "reason": getattr(exc, "message", str(exc)),
                    "origin_root": leaf["origin_root"],
                }
                sid = leaf.get("skill_id")
                if sid:
                    rej_row["skill_id"] = str(sid)
                rejected.append(rej_row)
                continue
            contract = descriptors["skill-contract.yml"]["parsed"]
            template = descriptors["workspace-template.yml"]["parsed"] if "workspace-template.yml" in descriptors else None
            parsed_leaves.append({**leaf, "contract": contract, "template": template})

        if classes_file is not None:
            page_classes = _read_yaml(classes_file)
            if (
                not isinstance(page_classes, dict)
                or not isinstance(page_classes.get("page_classes"), dict)
                or not page_classes["page_classes"]
            ):
                raise failed(f"{classes_file}: has no 'page_classes:' mapping with at least one class")
        else:
            page_classes = assemble_page_classes(parsed_leaves, shared_dirs, pc_schema_file)

        if tree_file is not None:
            tree = load_tree(tree_file)
        else:
            tree = assemble_document_tree(parsed_leaves, shared_dirs, schema_file)

        classes = known_page_classes(tree, page_classes, shared_dirs=shared_dirs)
        loaded: dict[str, dict[str, Any]] = {}
        for leaf in parsed_leaves:
            base = Path(leaf["path"])
            contract = leaf["contract"]
            template = leaf["template"]
            reason = _leaf_checks(leaf, contract, template, classes)
            if reason:
                rej_row = {
                    "path": str(base),
                    "code": "ERR-FRAME-INVALID",
                    "reason": f"{base / 'skill-contract.yml'}: {reason}",
                    "origin_root": leaf["origin_root"],
                }
                sid = leaf.get("skill_id")
                if sid:
                    rej_row["skill_id"] = str(sid)
                rejected.append(rej_row)
                continue
            from architect_framework.application.kernel.context_broker import check_package_integrity  # noqa: PLC0415

            pkg_status, modified_files = check_package_integrity(base)
            loaded[leaf["key"]] = {
                **leaf,
                "wave": (template or {}).get("wave"),
                "package_status": pkg_status,
                "modified_files": modified_files,
            }
        by_cluster: dict[str, list[dict[str, Any]]] = {}
        for entry in loaded.values():
            if entry["kind"] == "domain":
                by_cluster.setdefault(entry["group_id"], []).append(entry)
        for cluster, reason in sorted(_wave_conflicts(by_cluster).items()):
            for entry in by_cluster[cluster]:
                rej_row = {
                    "path": entry["path"],
                    "code": "ERR-FRAME-INVALID",
                    "reason": f"{entry['path']}: {reason}",
                    "origin_root": entry["origin_root"],
                }
                sid = entry.get("skill_id")
                if sid:
                    rej_row["skill_id"] = str(sid)
                rejected.append(rej_row)
                loaded.pop(entry["key"], None)
        leaves = [loaded[k] for k in sorted(loaded)]
        rejected.sort(key=lambda r: (r["path"], r["reason"]))
        return _assemble(tree, tree_file, classes_file, page_classes, shared_dirs, merged, leaves, rejected)
    except SchemaError:
        raise
    except Exception as exc:  # noqa: BLE001  # justified: every derivation exception is one error code (S10.11)
        raise failed(f"{type(exc).__name__}: {exc}") from exc


def _derive_skill_bands(bands: list[dict[str, Any]], leaves: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], set[str]]:
    """Expand bands with top-level directories and root files declared by active task leaves."""
    known_prefixes = {str(b["path"]) for b in bands if b.get("path")}
    extra_band_dirs: set[str] = set()
    root_allowed: set[str] = set()
    for leaf in leaves:
        if leaf["kind"] != "task":
            continue
        for item in leaf["contract"].get("required_outputs") or []:
            raw = str(item.get("path", "") if isinstance(item, dict) else item).removeprefix("<output_root>/").lstrip("/")
            if not raw.startswith(ARCHITECTURE_ROOT):
                continue
            rel = raw[len(ARCHITECTURE_ROOT):]
            if any(rel.startswith(p) for p in known_prefixes):
                continue
            if "/" in rel:
                top_dir = rel.split("/", 1)[0] + "/"
                extra_band_dirs.add(top_dir)
            elif rel:
                root_allowed.add(raw)

    expanded = [dict(b) for b in bands]
    if root_allowed:
        for b in expanded:
            if b.get("id") == "root":
                existing = set(str(x) for x in (b.get("allowed_paths") or ()))
                b["allowed_paths"] = sorted(existing | root_allowed)
                break
        else:
            expanded.append({"id": "root", "path": "", "from_level": "seed", "slots": [], "allowed_paths": sorted(root_allowed)})
    for band_dir in sorted(extra_band_dirs):
        band_id = band_dir.rstrip("/")
        expanded.append({"id": band_id, "path": band_dir, "from_level": "seed", "source": "skill_derived", "slots": []})
    return expanded, root_allowed


def _assemble(
    tree: dict[str, Any],
    tree_file: Path | None,
    classes_file: Path | None,
    page_classes: dict[str, Any],
    shared_dirs: list[Path],
    merged: dict[str, Any],
    leaves: list[dict[str, Any]],
    rejected: list[dict[str, Any]],
) -> dict[str, Any]:
    def with_template(slot: Any) -> Any:
        if isinstance(slot, dict) and slot.get("kind") not in NON_PROSE_SLOT_KINDS and not slot.get("template"):
            default = page_classes["page_classes"].get(slot.get("page_class"), {}).get("template")
            if default:
                return {**slot, "template": default}
        return slot

    base_bands = _banded(tree)
    bands, root_allowed = _derive_skill_bands(base_bands, leaves)
    band_prefixes = [ARCHITECTURE_ROOT + str(b["path"]) for b in bands if b.get("path")]
    raw_module_slots = tree.get("module_slots")
    if raw_module_slots is None:
        module_slots = _base_skill_contract_module_slots(shared_dirs)
    else:
        module_slots = [{**s, "owner": _resolve_owner_token(s.get("owner"))} for s in raw_module_slots]
    evidence_vocabulary = _extract_vocabulary({**tree, "module_slots": module_slots}, page_classes, leaves)
    domains: dict[str, dict[str, Any]] = {}
    families: dict[str, dict[str, Any]] = {}
    skeleton_domains: dict[str, Any] = {}
    skeleton_tasks: dict[str, Any] = {}
    inputs: dict[str, Any] = {}
    outputs: dict[str, Any] = {}
    for leaf in leaves:
        contract, template = leaf["contract"], leaf["template"]
        info = {
            **contract,
            "id": leaf["skill_id"],
            "skill_id": leaf["skill_id"],
            "key": leaf["key"],
            "origin_root": leaf["origin_root"],
        }
        listed = [dict(o) for o in contract.get("required_outputs") or []]
        extra_in = [x for x in contract.get("required_inputs") or [] if x not in UNIVERSAL_INPUTS]
        inputs[leaf["key"]] = {"inputs": [*UNIVERSAL_INPUTS, *extra_in], "optional_inputs": list(contract.get("optional_inputs") or []), "forbidden_inputs": list(contract.get("forbidden_inputs") or [])}
        outputs[leaf["key"]] = {"required_outputs": listed, "owns": list(contract.get("owns") or []), "forbidden_writes": list(contract.get("forbidden_writes") or [])}
        if leaf["kind"] == "domain":
            group = domains.setdefault(leaf["group_id"], {"cluster_id": leaf["group_id"], "number": _number_of(leaf["group_id"]), "title": title_of(leaf["group_id"]), "iso_aspects": set(), "members": [], "leaves": []})
            group["iso_aspects"] |= {str(x) for x in contract.get("iso_aspects") or []}
            group["members"].append({"leaf": leaf["skill_id"], "role": contract.get("role", "")})
            group["leaves"].append(info)
            norm_slots = [with_template(s) for s in (template or {}).get("slots") or []]
            norm_modules = [with_template(s) for s in (template or {}).get("output_modules") or []]
            skeleton_domains[leaf["key"]] = {"owns_root": (template or {}).get("owns_root"), "wave": leaf["wave"] or tree["domain_wave"], "slots": norm_slots, "output_modules": norm_modules, "required_outputs": listed}
        else:
            group = families.setdefault(leaf["group_id"], {"family_id": leaf["group_id"], "number": _number_of(leaf["group_id"]), "title": title_of(leaf["group_id"]), "leaves": []})
            used = bool(listed) and all(
                any(o["path"].startswith(p) for p in band_prefixes) or o["path"] in root_allowed
                for o in listed
            )
            group["leaves"].append({**info, "used_in_1_0_0": used, "compatible_domain_clusters": list(contract.get("compatible_domain_clusters") or [])})
            skeleton_tasks[leaf["key"]] = {"outputs": listed, "used_in_1_0_0": used}
    for group in domains.values():
        group["iso_aspects"] = sorted(group["iso_aspects"])
        group["members"].sort(key=lambda m: m["leaf"])
        group["leaves"].sort(key=lambda m: m["id"])
    for group in families.values():
        group["leaves"].sort(key=lambda m: m["id"])
    ordered_domains = sorted(domains.values(), key=lambda g: (g["number"], g["cluster_id"]))
    ordered_families = sorted(families.values(), key=lambda g: (g["number"], g["family_id"]))
    digest_parts = [DERIVER_VERSION, *sorted(evidence_vocabulary.declared)]
    for r in merged["roots"]:
        r_key = "<bundled>" if r.get("origin") == "bundled" else r["path"]
        digest_parts.append(
            f"root:{r['priority']}:{r_key}:{r.get('origin', '')}:{r['valid']}:{r['digest'] or ''}:{r.get('reason') or ''}"
        )
    for leaf in leaves:
        origin_key = "<bundled>" if leaf.get("origin") == "bundled" else leaf["origin_root"]
        digest_parts.append(
            f"origin:{leaf['key']}:{origin_key}:{leaf.get('package_status', 'absent')}:{','.join(leaf.get('modified_files') or ())}"
        )
        for name in sorted(leaf["descriptor_digests"]):
            digest_parts.append(f"{leaf['key']}/{name}:{leaf['descriptor_digests'][name]}")
    digest_parts += [f"rejected:{r['path']}:{r['code']}:{r['reason']}" for r in rejected]
    tree_digest = hashlib.sha256(tree_file.read_bytes()).hexdigest() if tree_file is not None else hashlib.sha256(_json(tree)).hexdigest()
    classes_digest = hashlib.sha256(classes_file.read_bytes()).hexdigest() if classes_file is not None else hashlib.sha256(_json(page_classes)).hexdigest()
    digest_parts += [tree_digest, classes_digest]
    for sd in shared_dirs:
        bsc = sd / "contracts" / "base-skill-contract.yml"
        if bsc.is_file():
            digest_parts.append(f"bsc:{hashlib.sha256(bsc.read_bytes()).hexdigest()}")
    digest = hashlib.sha256("\n".join(digest_parts).encode("utf-8")).hexdigest()
    manifest = {
        "catalog_digest": digest,
        "deriver_version": DERIVER_VERSION,
        "roots": [
            {
                k: v
                for k, v in {
                    "path": r["path"],
                    "origin": r.get("origin", ""),
                    "priority": r["priority"],
                    "digest": r["digest"],
                    "valid": r["valid"],
                    "reason": r.get("reason"),
                }.items()
                if v is not None or k == "digest"
            }
            for r in merged["roots"]
        ],
        "leaves": [
            {
                k: v
                for k, v in {
                    "key": x["key"],
                    "kind": x["kind"],
                    "origin_root": x["origin_root"],
                    "overridden_origin": x.get("overridden_origin"),
                    "descriptor_digests": x["descriptor_digests"],
                    "package_status": x.get("package_status", "absent"),
                    "modified_files": x.get("modified_files") or None,
                }.items()
                if v is not None
            }
            for x in leaves
        ],
        "rejected": [
            {
                k: v
                for k, v in {
                    "path": r["path"],
                    "code": r["code"],
                    "reason": r["reason"],
                    "skill_id": r.get("skill_id"),
                }.items()
                if v is not None
            }
            for r in rejected
        ],
    }
    catalog = {"catalog_digest": digest, "deriver_version": DERIVER_VERSION, "domains": ordered_domains, "task_families": ordered_families}
    skeleton = {
        "catalog_digest": digest,
        "levels": list(LEVELS),
        "evidence_vocabulary": evidence_vocabulary.to_dict(),
        "global": {"bands": bands, "waves": tree["waves"], "domain_wave": tree["domain_wave"], "module_slots": module_slots},
        "domains": skeleton_domains,
        "tasks": skeleton_tasks,
    }
    files = {"manifest.json": _json(manifest), "catalog.json": _json(catalog), "skeleton.json": _json(skeleton), "inputs.json": _json({"catalog_digest": digest, "universal": list(UNIVERSAL_INPUTS), "leaves": inputs}), "outputs.json": _json({"catalog_digest": digest, "leaves": outputs})}
    return {"catalog_digest": digest, "files": files}


def write(derived_root: Path | str, derived: dict[str, Any]) -> Path:
    """Write `<derived_root>/<digest>/` once and atomically; an existing folder is immutable and returned as is."""
    target: Path = Path(derived_root) / str(derived["catalog_digest"])
    if target.is_dir():
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{derived['catalog_digest'][:12]}-", dir=target.parent))
    try:
        for name, data in derived["files"].items():
            (staging / name).write_bytes(data)
        try:
            os.replace(staging, target)
        except OSError:
            if not target.is_dir():
                raise
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return target


def derive_and_write(derived_root: Path | str, roots: list[SkillRoot], plugin_root: Path | str, **kwargs: Any) -> tuple[Path, dict[str, Any]]:
    derived = derive(roots, plugin_root, **kwargs)
    return write(derived_root, derived), derived


def _validate_manifest(manifest: Any, label: str) -> dict[str, Any]:
    if not isinstance(manifest, dict):
        raise failed(f"{label} manifest must be a JSON object")
    if not isinstance(manifest.get("catalog_digest"), str) or not manifest["catalog_digest"]:
        raise failed(f"{label} manifest is missing catalog_digest")
    if not isinstance(manifest.get("roots"), list) or not isinstance(manifest.get("leaves"), list):
        raise failed(f"{label} manifest must contain roots and leaves lists")
    if any(not isinstance(r, dict) or not isinstance(r.get("path"), str) for r in manifest["roots"]):
        raise failed(f"{label} manifest has malformed root entry")
    if any(not isinstance(x, dict) or not isinstance(x.get("key"), str) for x in manifest["leaves"]):
        raise failed(f"{label} manifest has malformed leaf entry")
    return manifest


def diff_manifests(pinned_manifest: Any, current_manifest: Any) -> dict[str, Any]:
    """Compare a run's pinned manifest.json against the current manifest.json (SPEC_12 S12.1 #15)."""
    pinned, current = _validate_manifest(pinned_manifest, "pinned"), _validate_manifest(current_manifest, "current")
    p_roots = {r["path"]: r for r in pinned["roots"]}
    c_roots = {r["path"]: r for r in current["roots"]}
    roots_added = [c_roots[k] for k in sorted(c_roots.keys() - p_roots.keys())]
    roots_removed = [p_roots[k] for k in sorted(p_roots.keys() - c_roots.keys())]
    roots_changed = [
        {
            "path": k,
            "pinned_origin": p_roots[k].get("origin"),
            "current_origin": c_roots[k].get("origin"),
            "pinned_digest": p_roots[k].get("digest"),
            "current_digest": c_roots[k].get("digest"),
            "pinned_valid": p_roots[k].get("valid"),
            "current_valid": c_roots[k].get("valid"),
            "pinned_reason": p_roots[k].get("reason"),
            "current_reason": c_roots[k].get("reason"),
            "pinned_priority": p_roots[k].get("priority"),
            "current_priority": c_roots[k].get("priority"),
        }
        for k in sorted(p_roots.keys() & c_roots.keys())
        if (
            p_roots[k].get("origin"),
            p_roots[k].get("digest"),
            p_roots[k].get("valid"),
            p_roots[k].get("reason"),
            p_roots[k].get("priority"),
        )
        != (
            c_roots[k].get("origin"),
            c_roots[k].get("digest"),
            c_roots[k].get("valid"),
            c_roots[k].get("reason"),
            c_roots[k].get("priority"),
        )
    ]
    p_leaves = {x["key"]: x for x in pinned["leaves"]}
    c_leaves = {x["key"]: x for x in current["leaves"]}
    leaves_added = [{"key": k, "origin_root": c_leaves[k].get("origin_root", "")} for k in sorted(c_leaves.keys() - p_leaves.keys())]
    leaves_removed = [{"key": k, "origin_root": p_leaves[k].get("origin_root", "")} for k in sorted(p_leaves.keys() - c_leaves.keys())]
    leaves_changed: list[dict[str, Any]] = []
    for k in sorted(p_leaves.keys() & c_leaves.keys()):
        pl, cl = p_leaves[k], c_leaves[k]
        origin_changed = pl.get("origin_root") != cl.get("origin_root")
        desc_changed = pl.get("descriptor_digests") != cl.get("descriptor_digests")
        pkg_changed = (pl.get("package_status"), pl.get("modified_files")) != (cl.get("package_status"), cl.get("modified_files"))
        if origin_changed or desc_changed or pkg_changed:
            leaves_changed.append({"key": k, "pinned_origin": pl.get("origin_root", ""), "current_origin": cl.get("origin_root", ""), "origin_changed": origin_changed, "descriptor_changed": desc_changed, "package_status_changed": pkg_changed})
    packages_modified = [{"key": x["key"], "origin_root": x.get("origin_root", ""), "modified_files": list(x.get("modified_files") or [])} for x in current["leaves"] if x.get("package_status") == "modified"]
    changed = bool(pinned["catalog_digest"] != current["catalog_digest"] or roots_added or roots_removed or roots_changed or leaves_added or leaves_removed or leaves_changed)
    return {"changed": changed, "pinned_digest": pinned["catalog_digest"], "current_digest": current["catalog_digest"], "roots_added": roots_added, "roots_removed": roots_removed, "roots_changed": roots_changed, "leaves_added": leaves_added, "leaves_removed": leaves_removed, "leaves_changed": leaves_changed, "packages_modified": packages_modified}
