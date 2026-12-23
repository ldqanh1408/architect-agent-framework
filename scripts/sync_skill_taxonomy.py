"""Check a trusted skills checkout; --write syncs taxonomy-declared class defaults and base_class."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import jsonschema
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from architect_framework.domain.conditions import condition_evidence_kinds
from architect_framework.infrastructure.skills.root_discovery import discover

SYNCED_SCHEMAS: tuple[tuple[str, str], ...] = (
    ("_shared/schemas/workspace-template.schema.json", "architect_framework/infrastructure/skills/workspace-template.schema.json"),
    ("_shared/schemas/skill-contract.schema.json", "architect_framework/infrastructure/skills/skill-contract.schema.json"),
)


def merge_taxonomy(source: Path) -> dict[str, Any]:
    """Run only the maintainer-selected checkout's build tool, never a discovered root."""
    with tempfile.TemporaryDirectory() as tmp:
        output = Path(tmp) / "taxonomy.yml"
        subprocess.run(
            [sys.executable, "-B", str(source / "tools/build/merge_taxonomy_fragments.py"),
             "--taxonomy-dir", str(source / "_shared/taxonomy.d"), "--check-collisions", "--out", str(output)],
            check=True, stdout=sys.stderr,
        )
        return yaml.load(output.read_bytes(), Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))


def sync_defaults(original: str, taxonomy: dict[str, Any]) -> str:
    """Keep framework-specific form rules, comments and aliases intact while syncing template and base_class."""
    classes = yaml.safe_load(original)["page_classes"]
    seen = set()
    for row in taxonomy["page_classes"]:
        key = row["id"]
        asset = row["default_template"]
        base_class = row.get("base_class")
        if key in seen or not re.fullmatch(r"[a-z0-9_]+", key):
            raise ValueError(f"Duplicate or invalid page class {key!r}")
        seen.add(key)
        if not re.fullmatch(r"_shared/assets/output-template-[a-z0-9-]+\.md", asset):
            raise ValueError(f"Unsupported taxonomy default_template for {key}: {asset}")
        if base_class is not None and not re.fullmatch(r"[a-z][a-z0-9_]*", str(base_class)):
            raise ValueError(f"Unsupported taxonomy base_class for {key}: {base_class!r}")
        name = Path(asset).name
        if key not in classes:
            entry = f"\n  {key}:\n    template: {name}\n"
            if base_class:
                entry += f"    base_class: {base_class}\n"
            original = original.rstrip() + entry
            continue
        if classes[key]["template"] != name:
            pattern = rf"(?ms)(^  {key}:\n(?:^    [^\n]*\n)*?    template: )[^\n]+"
            original, count = re.subn(pattern, rf"\g<1>{name}", original)
            if count != 1:
                raise ValueError(f"Cannot safely update page-classes.yml template for {key}")
        if base_class and classes[key].get("base_class") != base_class:
            if "base_class" in classes[key]:
                pattern = rf"(?ms)(^  {key}:\n(?:^    [^\n]*\n)*?    base_class: )[^\n]+"
                original, count = re.subn(pattern, rf"\g<1>{base_class}", original)
            else:
                pattern = rf"(?ms)(^  {key}:\n(?:^    [^\n]*\n)*?    template: [^\n]+\n)"
                original, count = re.subn(pattern, rf"\g<1>    base_class: {base_class}\n", original)
            if count != 1:
                raise ValueError(f"Cannot safely update page-classes.yml base_class for {key}")
    jsonschema.validate(yaml.safe_load(original), json.loads((ROOT / "contracts/schemas/page-classes.schema.json").read_bytes()))
    return original


def check_schema_parity(source: Path, target_root: Path = ROOT) -> list[dict[str, str]]:
    """Return any byte-level drift between upstream skills schemas and AAF's copied schemas."""
    drift: list[dict[str, str]] = []
    for src_rel, dst_rel in SYNCED_SCHEMAS:
        src = source / src_rel
        dst = target_root / dst_rel
        if not src.is_file():
            drift.append({"schema": src_rel, "reason": "missing_in_source"})
        elif not dst.is_file():
            drift.append({"schema": dst_rel, "reason": "missing_in_framework"})
        elif src.read_bytes() != dst.read_bytes():
            drift.append({"schema": dst_rel, "source": src_rel, "reason": "byte_mismatch"})
    return drift


def report_gaps(classes: dict, tree: dict, vocabulary: dict, assets: Path) -> dict:
    emitted = {str(name) for name in (vocabulary.get("emitted") or ())}
    bound = emitted | {str(name) for name in (vocabulary.get("derived") or ())}
    unbound: dict[str, list[str]] = {}
    missing = []
    for key, spec in classes.items():
        for form, rule in spec.get("forms", {}).items():
            for token in condition_evidence_kinds(rule.get("when", "always")):
                if token not in emitted:
                    unbound.setdefault(token, []).append(f"page-classes.yml/{key}/forms/{form}/when")
        if not (assets / spec["template"]).is_file():
            missing.append({"source": "page-classes.yml", "id": key, "file": spec["template"]})
    for group in [*tree["bands"], {"slots": tree.get("module_slots", [])}]:
        for slot in group["slots"]:
            for token in condition_evidence_kinds(slot.get("when", "always")):
                if token not in bound:
                    unbound.setdefault(token, []).append(f"document-tree.yml/{slot.get('id', slot.get('path'))}/when")
            if slot.get("template") and not (assets / slot["template"]).is_file():
                missing.append({"source": "document-tree.yml", "id": slot.get("id", slot.get("path")), "file": slot["template"]})
    return {"unbound_form_conditions": unbound, "missing_templates": missing}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Trusted architect-agent-skills source checkout (runs its merger)")
    parser.add_argument("--write", action="store_true")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit non-zero if rejected, unbound_form_conditions, missing_templates, defaults_changed, or schema_drift is non-empty.",
    )
    args = parser.parse_args()
    source = args.source.resolve()
    taxonomy = merge_taxonomy(source)
    contracts = ROOT / "contracts"
    from architect_framework.application.evidence_vocabulary import derive_evidence_vocabulary
    from architect_framework.infrastructure.skills.catalog_deriver import (
        assemble_document_tree_from_root,
        assemble_page_classes_from_root,
    )

    assembled_pc = assemble_page_classes_from_root(ROOT / "exported_skills", contracts / "schemas" / "page-classes.schema.json")
    original = yaml.safe_dump(assembled_pc, sort_keys=False, allow_unicode=True)
    updated = sync_defaults(original, taxonomy)
    current = yaml.safe_load(original)["page_classes"]
    synced = yaml.safe_load(updated)["page_classes"]
    effective = synced if args.write else current

    assembled_tree = assemble_document_tree_from_root(source, contracts / "schemas" / "document-tree.schema.json")
    emitted, derived = derive_evidence_vocabulary(assembled_tree, {"page_classes": effective})
    report = report_gaps(
        effective,
        assembled_tree,
        {"emitted": sorted(emitted), "derived": sorted(derived)},
        source / "_shared/assets",
    )
    catalog = discover(source, ROOT)
    schema_drift = check_schema_parity(source, ROOT)
    defaults_changed = current != synced
    report.update(
        packages=len(taxonomy["domains"]) + len(taxonomy["tasks"]),
        workspace_slots=len(taxonomy["workspace_slots"]),
        rejected=catalog["rejected"],
        defaults_changed=defaults_changed,
        schema_drift=schema_drift,
        template_drift=[
            {"id": key, "source": "taxonomy.d", "file": spec["template"], "previous": current.get(key, {}).get("template")}
            for key, spec in synced.items()
            if current.get(key, {}).get("template") != spec["template"]
        ],
        base_class_drift=[
            {"id": key, "source": "taxonomy.d", "base_class": spec.get("base_class"), "previous": current.get(key, {}).get("base_class")}
            for key, spec in synced.items()
            if current.get(key, {}).get("base_class") != spec.get("base_class")
        ],
    )
    print(json.dumps(report, indent=2))
    if args.strict:
        has_gap = bool(
            (defaults_changed and not args.write)
            or report["rejected"]
            or report["unbound_form_conditions"]
            or report["missing_templates"]
            or schema_drift
        )
        return int(has_gap)
    return int(defaults_changed and not args.write)


if __name__ == "__main__":
    raise SystemExit(main())
