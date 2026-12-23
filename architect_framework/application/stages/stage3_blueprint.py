"""Stage 3 page blueprint validation at commit (SPEC_09 S09.5/S09.6, P07-10).

Enforces at job commit time (``architect_job_complete`` / ``step08_check_content``):
1. Known ``page_class`` against ``contracts/page-classes.yml`` (``rule="unknown_page_class"``).
2. ADR pages (``page_class: adr``) validated through the exact same path with zero ADR engine.
3. Required template H2 sections in order (``rule="missing_section"`` / ``"section_order"``).
4. Contract section form fence (``validate_page_form``).
5. Owning leaf ``provenance.frontmatter`` non-empty fields (``rule="missing_provenance"``).
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from architect_framework.application import markdown_meta, ports as app_ports
from architect_framework.application.stages.stage2_form_class import assert_page_form_fixed
from architect_framework.application.stages.stage3_page_structure import validate_page_structure
from architect_framework.application.stages.stage3_page_validation import (
    load_page_classes_catalog,
    validate_page_form,
)
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import SchemaError

_LOG = logging.getLogger(__name__)


def _norm_rel(path: str) -> str:
    norm = str(path).strip().replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    return norm


def _safe_json_obj(path: Path) -> dict[str, Any]:
    if not path.is_file() or path.is_symlink() or getattr(path, "is_junction", lambda: False)():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError) as exc:
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Corrupt or unreadable JSON in {path.name}: {exc}") from exc


def _safe_job_name(job_id: str) -> str:
    return job_id.replace(":", "_").replace("/", "_").replace("\\", "_")


def _load_job_context(workspace_root: Path, job_id: str, rel_path: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    layout = layout_for(workspace_root)
    jobs_dir = layout.path("jobs_dir")
    safe = _safe_job_name(job_id)
    job_rec = (
        _safe_json_obj(jobs_dir / f"{safe}.json")
        or _safe_json_obj(jobs_dir / f"{job_id}.json")
        or (_safe_json_obj(jobs_dir / job_id / "job_envelope.json") if job_id and "\x00" not in job_id and ".." not in job_id else {})
    )
    env: dict[str, Any] = {}
    if job_id and "\x00" not in job_id and ".." not in job_id:
        env = _safe_json_obj(jobs_dir / job_id / "task_envelope.json")
    if not env and safe and ".." not in safe:
        env = _safe_json_obj(jobs_dir / safe / "task_envelope.json")
    preview = _safe_json_obj(layout.path("tree_preview"))
    node: dict[str, Any] = {}
    for item in preview.get("nodes") or ():
        if isinstance(item, Mapping) and _norm_rel(str(item.get("path") or "")) == rel_path:
            node = dict(item)
            break
    return job_rec, env, node


def _load_extended_base_contract(contract: Mapping[str, Any], search_roots: Sequence[Path]) -> Mapping[str, Any]:
    extends = contract.get("extends")
    if not isinstance(extends, str) or not extends.strip():
        return {}
    rel = extends.strip().replace("\\", "/").lstrip("/")
    if ".." in Path(rel).parts:
        return {}
    for base in search_roots:
        if not base or not base.is_dir():
            continue
        cand = base / rel
        if cand.is_symlink() or not cand.is_file():
            continue
        try:
            loaded = app_ports.get_yaml_parser().safe_load(cand.read_text(encoding="utf-8"))
        except (OSError, app_ports.YamlParseError):
            continue
        if isinstance(loaded, Mapping):
            return loaded
    return {}


def _extract_provenance_from_contract(
    contract_raw: Any,
    rel_path: str,
    *,
    search_roots: Sequence[Path] = (),
) -> tuple[list[str], str | None, str | None]:
    if isinstance(contract_raw, str) and contract_raw.strip():
        try:
            contract = app_ports.get_yaml_parser().safe_load(contract_raw)
        except app_ports.YamlParseError as exc:
            raise SchemaError(
                "ERR-SCHEMA-VALIDATION-FAILED",
                f"Invalid YAML in skill contract for {rel_path}: {exc}",
            ) from exc
    elif isinstance(contract_raw, Mapping):
        contract = dict(contract_raw)
    else:
        return [], None, None
    if not isinstance(contract, Mapping):
        return [], None, None
    prov = contract.get("provenance")
    if not isinstance(prov, Mapping) and contract.get("extends"):
        base_doc = _load_extended_base_contract(contract, search_roots)
        prov = base_doc.get("provenance")
    fields = [
        str(x).strip()
        for x in (prov.get("frontmatter") or () if isinstance(prov, Mapping) else ())
        if isinstance(x, str) and x.strip()
    ]
    out_class: str | None = None
    out_tmpl: str | None = None
    for out in contract.get("required_outputs") or ():
        if isinstance(out, Mapping) and _norm_rel(str(out.get("path") or "")) == rel_path:
            if isinstance(out.get("page_class"), str) and out["page_class"].strip():
                out_class = out["page_class"].strip()
            if isinstance(out.get("template"), str) and out["template"].strip():
                out_tmpl = out["template"].strip()
            break
    return fields, out_class, out_tmpl


def _skill_contract_roots(workspace_root: Path, frame_catalog: Any = None) -> list[Path]:
    roots: list[Path] = []
    if frame_catalog is not None and getattr(frame_catalog, "exported_skills_dir", None):
        roots.append(Path(frame_catalog.exported_skills_dir))
    try:
        port_fc = app_ports.get_frame_catalog()
    except RuntimeError as exc:
        _LOG.debug("Frame catalog port unbound during blueprint lookup: %s", exc)
    else:
        if getattr(port_fc, "exported_skills_dir", None):
            roots.append(Path(port_fc.exported_skills_dir))
    roots.append(Path(workspace_root).resolve() / "exported_skills")
    roots.append(Path(__file__).resolve().parents[3] / "exported_skills")
    return roots


def _find_skill_contract_fields(workspace_root: Path, skill_id: str, rel_path: str, frame_catalog: Any = None) -> tuple[list[str], str | None, str | None]:
    if not skill_id:
        return [], None, None
    roots = _skill_contract_roots(workspace_root, frame_catalog=frame_catalog)
    for base in roots:
        if not base.is_dir():
            continue
        for candidate in base.rglob("skill-contract.yml"):
            if candidate.parent.name != skill_id:
                continue
            try:
                text = candidate.read_text(encoding="utf-8")
            except OSError as exc:
                raise SchemaError(
                    "ERR-SCHEMA-VALIDATION-FAILED",
                    f"Unreadable skill contract {candidate}: {exc}",
                ) from exc
            return _extract_provenance_from_contract(text, rel_path, search_roots=(base, *roots))
    return [], None, None


def _provenance_fields_from_mapping(source: Mapping[str, Any]) -> list[str]:
    if not isinstance(source, Mapping):
        return []
    direct = source.get("provenance_frontmatter")
    if isinstance(direct, Sequence) and not isinstance(direct, (str, bytes)):
        return [str(x).strip() for x in direct if isinstance(x, str) and x.strip()]
    prov = source.get("provenance")
    if isinstance(prov, Mapping):
        fm = prov.get("frontmatter")
        if isinstance(fm, Sequence) and not isinstance(fm, (str, bytes)):
            return [str(x).strip() for x in fm if isinstance(x, str) and x.strip()]
    return []


def frontmatter_page_class(content: str, rel_path: str = "") -> str | None:
    """The ``page_class`` a page declares in YAML front matter, read as Stage 3 reads ``form`` (S25.54)."""
    try:
        meta = markdown_meta.front_matter(content)
    except markdown_meta.FrontMatterError as exc:
        raise SchemaError("ERR-PAGE-STRUCTURE", f"Page '{rel_path}' has {exc}") from exc
    value = meta.data.get("page_class") if meta is not None else None
    return (str(value).strip() or None) if value else None


def validate_page_blueprint_for_job(
    workspace_root: Path | str,
    job_id: str,
    page_path: str,
    content: str,
    *,
    asset_resolver: Any | None = None,
    frame_catalog: Any | None = None,
    slot: Mapping[str, Any] | None = None,
    page_class: str | None = None,
    provenance_fields: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Validate page_class, template sections, form fence, and provenance frontmatter at commit."""
    root = Path(workspace_root).resolve()
    rel = _norm_rel(page_path)
    try:
        fm = markdown_meta.front_matter(content)
    except markdown_meta.FrontMatterError as exc:
        raise SchemaError(
            "ERR-PAGE-STRUCTURE",
            f"Page '{rel}' has {exc}",
            details={"path": rel, "rule": "invalid_frontmatter"},
        ) from exc

    fm_data = fm.data if fm is not None else {}
    raw_decl_class = fm_data.get("page_class")
    declared_class = str(raw_decl_class).strip() if isinstance(raw_decl_class, str) and raw_decl_class.strip() else None

    job_rec, env, node = _load_job_context(root, job_id, rel)
    env_node = env.get("node") if isinstance(env.get("node"), Mapping) else {}
    env_tmpl = env.get("template") if isinstance(env.get("template"), Mapping) else {}
    job_class = str(
        page_class
        or (slot or {}).get("page_class")
        or job_rec.get("page_class")
        or env.get("page_class")
        or env_node.get("page_class")
        or ""
    ).strip() or None
    node_class = str(node.get("page_class") or "").strip() or None
    eff_class = declared_class or job_class or node_class

    catalog = load_page_classes_catalog()
    page_classes = set(catalog.get("page_classes", {}).keys())
    bsc_path = Path(__file__).resolve().parents[3] / "exported_skills" / "_shared" / "contracts" / "base-skill-contract.yml"
    if bsc_path.is_file():
        from architect_framework.domain.ports.contract_port import parse_yaml_string  # noqa: PLC0415

        bsc = parse_yaml_string(bsc_path.read_text(encoding="utf-8"))
        if isinstance(bsc, Mapping):
            enum = (bsc.get("output_contract_standard") or {}).get("page_class_enum")
            if isinstance(enum, list):
                page_classes.update(str(item) for item in enum if item)
    if eff_class and eff_class not in page_classes:
        raise SchemaError(
            "ERR-PAGE-STRUCTURE",
            f"Page '{rel}' declares unknown page class '{eff_class}'",
            details={"path": rel, "rule": "unknown_page_class", "page_class": eff_class},
        )

    # Check form fence when declared in frontmatter or job/envelope metadata.
    form_class = declared_class or job_class
    fixed_form = assert_page_form_fixed(root, rel, form_class or "")
    if form_class:
        form_res = validate_page_form(rel, content, form_class, form=fixed_form or None, catalog=catalog)
        if not form_res.valid:
            first = form_res.violations[0]
            raise SchemaError(
                "ERR-PAGE-STRUCTURE",
                first.message,
                details={
                    "path": rel,
                    "rule": first.rule,
                    "page_class": form_class,
                    "form": form_res.form,
                    "section": first.section,
                    "violations": [v.to_dict() for v in form_res.violations],
                },
            )

    # Check required template H2 sections in order when job envelope/slot/frontmatter specifies class or template.
    eff_template = str(
        (slot or {}).get("template")
        or job_rec.get("template_identity")
        or env.get("template_identity")
        or env_tmpl.get("identity")
        or env_node.get("template")
        or ""
    ).strip() or None
    should_check_structure = bool(declared_class or job_class or eff_template or env)
    if should_check_structure:
        eff_slot: dict[str, Any] = dict(slot or {})
        eff_slot.setdefault("path", rel)
        if form_class:
            eff_slot.setdefault("page_class", form_class)
        elif node_class:
            eff_slot.setdefault("page_class", node_class)
        if eff_template:
            eff_slot.setdefault("template", eff_template)
        kind_val = (slot or {}).get("kind") or env_node.get("kind") or node.get("kind")
        if kind_val:
            eff_slot.setdefault("kind", kind_val)
        struct_res = validate_page_structure(
            rel,
            content,
            slot=eff_slot,
            page_class=eff_slot.get("page_class"),
            asset_resolver=asset_resolver,
        )
        struct_res.raise_for_status()

    # Check owning leaf provenance.frontmatter when declared on job/envelope/slot/skill-contract.
    req_prov = list(provenance_fields) if provenance_fields is not None else []
    if not req_prov:
        for src in (slot or {}, job_rec, env_node, node):
            req_prov = _provenance_fields_from_mapping(src)
            if req_prov:
                break
    if not req_prov and env.get("frame_contract"):
        req_prov, _, _ = _extract_provenance_from_contract(
            env.get("frame_contract"),
            rel,
            search_roots=_skill_contract_roots(root, frame_catalog=frame_catalog),
        )
    if not req_prov and (declared_class or job_class or env):
        owner_skill = str(
            job_rec.get("agent_id") or env.get("owner_skill") or env_node.get("owner_skill") or node.get("owner_skill") or ""
        ).strip()
        if owner_skill:
            req_prov, _, _ = _find_skill_contract_fields(root, owner_skill, rel, frame_catalog=frame_catalog)
    if req_prov:
        missing = [
            f for f in req_prov if f not in fm_data or fm_data.get(f) is None or not str(fm_data.get(f)).strip()
        ]
        if missing:
            raise SchemaError(
                "ERR-PAGE-STRUCTURE",
                f"Page '{rel}' missing required provenance frontmatter field(s): {', '.join(missing)}",
                details={"path": rel, "rule": "missing_provenance", "missing_fields": missing},
            )

    return {"valid": True, "path": rel, "page_class": eff_class, "provenance_checked": req_prov}
