"""Source alignment checks use isolated fixtures and an explicit external package."""

from pathlib import Path

import pytest
import yaml

from architect_framework.domain.errors import BridgeError, SchemaError
from architect_framework.infrastructure.skills.asset_resolver import AssetResolver
from architect_framework.infrastructure.skills.catalog_deriver import known_page_classes
from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog
from architect_framework.infrastructure.skills.skill_bridge_resolvers import SharedTemplateAndAssetResolver
from scripts.sync_skill_taxonomy import report_gaps, sync_defaults


def test_sync_is_idempotent_and_preserves_form_rules(tmp_path: Path):
    from scripts.sync_skill_taxonomy import check_schema_parity

    original = """schema_version: aaf-page-classes/v1.0
page_classes:
  api_contract:
    template: output-template-original.md
    clause_categories: [functional]
"""
    row = {"id": "api_contract", "base_class": "contract", "default_template": "_shared/assets/output-template-api-contract.md"}
    taxonomy = {"page_classes": [row, dict(row, id="other", base_class="overview")]}
    result = sync_defaults(original, taxonomy)
    assert result == sync_defaults(result, taxonomy)
    changed = sync_defaults(result, {"page_classes": [dict(row, base_class="mechanism", default_template="_shared/assets/output-template-new.md")]})
    changed_classes = yaml.safe_load(changed)["page_classes"]
    assert changed_classes["api_contract"]["template"] == "output-template-new.md"
    assert changed_classes["api_contract"]["base_class"] == "mechanism"
    classes = yaml.safe_load(result)["page_classes"]
    assert classes["api_contract"]["clause_categories"] == ["functional"]
    assert classes["api_contract"]["base_class"] == "contract"
    assert classes["other"]["base_class"] == "overview"
    assert classes["other"]["template"] == classes["api_contract"]["template"] == "output-template-api-contract.md"
    with pytest.raises(ValueError, match="Duplicate"):
        sync_defaults(original, {"page_classes": [row, row]})

    src = tmp_path / "src"
    dst = tmp_path / "dst"
    for rel in ("_shared/schemas/workspace-template.schema.json", "_shared/schemas/skill-contract.schema.json"):
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        (src / rel).write_text("{\"ok\": true}\n", encoding="utf-8")
    for rel in ("architect_framework/infrastructure/skills/workspace-template.schema.json", "architect_framework/infrastructure/skills/skill-contract.schema.json"):
        (dst / rel).parent.mkdir(parents=True, exist_ok=True)
        (dst / rel).write_text("{\"ok\": true}\n", encoding="utf-8")
    assert check_schema_parity(src, dst) == []
    (dst / "architect_framework/infrastructure/skills/workspace-template.schema.json").write_text("{\"ok\": false}\n", encoding="utf-8")
    drift = check_schema_parity(src, dst)
    assert len(drift) == 1 and drift[0]["reason"] == "byte_mismatch"


def test_unbound_conditions_and_missing_assets_keep_their_sources(tmp_path: Path):
    forms = {token: {"when": f"evidence.has('{token}')"} for token in ("declared", "derived_only", "unknown")}
    classes = {"demo": {"template": "missing.md", "forms": forms}}
    tree = {"bands": [{"slots": [{"id": "global", "when": "evidence.has('derived_only')", "template": "other.md"}]}]}
    vocab = {"emitted": ["declared"], "derived": ["derived_only"]}
    report = report_gaps(classes, tree, vocab, tmp_path)
    assert report["unbound_form_conditions"] == {
        "derived_only": ["page-classes.yml/demo/forms/derived_only/when"],
        "unknown": ["page-classes.yml/demo/forms/unknown/when"],
    }
    assert report["missing_templates"] == [
        {"id": "demo", "source": "page-classes.yml", "file": "missing.md"},
        {"id": "global", "source": "document-tree.yml", "file": "other.md"},
    ]


def test_workspace_cannot_supply_missing_plugin_or_declare_classes(tmp_path: Path):
    plugin = tmp_path / "missing"
    workspace = tmp_path / "workspace"
    assets = workspace / "skills/_shared/assets"
    assets.mkdir(parents=True)
    (assets / "output-template-imposter.md").write_text("untrusted", encoding="utf-8")
    assert known_page_classes({"bands": []}, {}, [assets.parent]) == set()
    catalog = FrameCatalog(workspace, plugin)
    assert catalog.plugin_root == plugin.resolve()
    with pytest.raises(SchemaError):
        _ = catalog.exported_skills_dir
    for resolver in (AssetResolver(workspace, plugin_root=plugin), SharedTemplateAndAssetResolver(workspace, plugin)):
        with pytest.raises(BridgeError):
            resolver.resolve_slot_template({"template": "output-template-imposter.md"})


def test_external_slot_precedes_class_default_and_unknown_fails(tmp_path: Path):
    package = tmp_path / "external"
    assets = package / "_shared/assets"
    assets.mkdir(parents=True)
    for name in ("explicit.md", "output-template-decision.md", "output-template-imposter.md"):
        (assets / name).write_text(name, encoding="utf-8")
    plugin = tmp_path / "plugin"
    for resolver in (AssetResolver(tmp_path, package, plugin), SharedTemplateAndAssetResolver(tmp_path, plugin, package)):
        assert resolver.resolve_slot_template({"page_class": "adr", "template": "explicit.md"}).asset_id == "explicit.md"
        resolved = resolver.resolve_slot_template({"page_class": "adr"})
        assert resolved.asset_id == "output-template-decision.md"
        assert resolved.origin == "external_package"
        with pytest.raises(BridgeError, match="imposter"):
            resolver.resolve_slot_template({"page_class": "imposter"})
