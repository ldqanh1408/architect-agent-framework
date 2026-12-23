"""Exercise the solver with already validated workspace and required output data."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from architect_framework.application import ports
from architect_framework.application.stages.stage2_derived_plan import (
    build_derived_frames,
    domain_wave_for,
    slot_template,
)
from architect_framework.application.stages.stage2_solver import (
    PlanInputs,
    SolvedPlan,
    _declared_directory,
    _solve_frame,
    _solve_task_frame,
    _task_variants,
    resolve_slot_path,
)
from architect_framework.application.stages.stage3_wave_budget import resolve_slot_for_node
from architect_framework.application.stages.stage4_attestations import _tree_nodes_error
from architect_framework.application.workspace_layout import is_document_page
from architect_framework.domain.errors import BridgeError, SchemaError
from architect_framework.domain.frame_constants import LEVELS

ROOT = Path(__file__).resolve().parents[1]


def test_slot_metadata_survives_module_merge_and_required_output_fallback() -> None:
    inputs = PlanInputs([], {}, {}, [], ["sales"], {}, "seed")
    plan = SolvedPlan()
    slot = {
        "slot_id": "overview",
        "path": "overview.md",
        "when": "always",
        "page_class": "overview",
        "title": "Slot title",
        "required_headings": ["Introduction", "Scope"],
        "wave": "w2",
        "kind": "content",
    }
    module = {
        "module_id": "overview",
        "path": "overview.md",
        "title": "Module title",
        "stem": "overview",
        "guide_ref": "overview.md",
    }
    frame = {
        "kind": "domain",
        "skill_id": "ledger",
        "ownership": {"owns": ["<output_root>/{submodule}/**"]},
        "workspace": {"contribution": "defined", "slots": [slot], "output_modules": [module]},
        "required_outputs": [
            {"path": "{submodule}/overview.md", "diataxis_quadrant": "explanation"},
            {"path": "{submodule}/verify.md", "page_class": "verification", "diataxis_quadrant": "reference"},
        ],
    }

    _solve_frame(frame, inputs, plan)

    overview, verify = plan.nodes
    assert overview["path"] == "sales/overview.md"
    assert overview["kind"] == "domain"
    assert overview["wave"] == 2
    assert overview["title"] == slot["title"]
    assert overview["required_headings"] == slot["required_headings"]
    assert overview["guide_ref"] == module["guide_ref"]
    assert overview["stem"] == module["stem"]
    assert overview["diataxis_quadrant"] == "explanation"
    assert "when" not in overview
    assert verify["diataxis_quadrant"] == "reference"


def test_non_document_artifacts_do_not_invalidate_the_signed_page_tree(tmp_path: Path) -> None:
    inputs = PlanInputs([], {}, {}, [], ["sales"], {}, "seed")
    plan = SolvedPlan()
    frame = {
        "kind": "domain",
        "skill_id": "ledger",
        "ownership": {"owns": ["<output_root>/{submodule}/**"]},
        "workspace": {
            "contribution": "defined",
            "slots": [
                {"path": "overview.md", "page_class": "overview"},
                {"path": "source-map.yml", "page_class": "diagram"},
            ],
        },
        "required_outputs": [{"path": "{submodule}/index.json", "page_class": "reference"}],
    }

    _solve_frame(frame, inputs, plan)

    assert [node["path"] for node in plan.nodes] == ["sales/overview.md"]
    assert {item["path"] for item in plan.skipped} == {"sales/source-map.yml", "sales/index.json"}
    assert is_document_page("architecture/sales/overview.md") is True
    assert is_document_page("architecture/sales/source-map.yml") is False
    assert _tree_nodes_error(tmp_path, [{"path": "architecture/sales/overview.md", "owner_skill": "ledger"}]) is None
    assert _tree_nodes_error(tmp_path, [{"path": "architecture/sales/source-map.yml", "owner_skill": "ledger"}]) is not None


def test_levels_match_document_tree_schema_enum() -> None:
    schema = json.loads((ROOT / "contracts" / "schemas" / "document-tree.schema.json").read_text(encoding="utf-8"))
    assert list(LEVELS) == schema["$defs"]["level"]["enum"]


def test_domain_wave_and_template_follow_source_and_rebound_contracts() -> None:
    skeleton = {
        "global": {"domain_wave": "w2"},
        "catalog": {"domains": [{"leaves": [{"key": "domain:core/ledger", "id": "ledger"}]}]},
        "domains": {"domain:core/ledger": {"owns_root": "architecture/02-domains/core/{submodule}/ledger"}},
    }
    assert domain_wave_for(skeleton) == "w2"
    frames = build_derived_frames(PlanInputs([], skeleton, {}, ["ledger"], ["sales"], {}, "seed"))
    assert frames["ledger"]["wave"] == "w2"

    original = ports.get_contract_repo()
    tree = dict(original.load("document-tree"), domain_wave="w3")
    classes = {
        "page_classes": {
            **original.load("page-classes")["page_classes"],
            "overview": {"template": "output-template-rebound-overview.md"},
        }
    }
    repo = Mock()
    overrides = {"document-tree": tree, "page-classes": classes}
    repo.load.side_effect = lambda name: overrides[name] if name in overrides else original.load(name)
    prev = ports.bind_ports(contract_repo=repo)
    try:
        assert domain_wave_for() == "w3"
        assert slot_template({}, "overview") == "output-template-rebound-overview.md"
        assert slot_template({"template": "output-template-explicit.md"}, "overview") == "output-template-explicit.md"
    finally:
        ports.bind_ports(contract_repo=prev.get("contract_repo"))


def test_declared_directory_task_variants_and_resolve_slot_path_edge_cases() -> None:
    env_path = "architecture/00-system-views/04-deployment/environments/{env}/uml-deployment-diagram.md"
    other_dir = "architecture/00-system-views/04-deployment/other-dir/{env}/uml-deployment-diagram.md"
    multi_path = "architecture/00-system-views/04-deployment/environments/{env}/{context}.md"

    assert _declared_directory(env_path, {}) == "env"
    assert _declared_directory(other_dir, {}) is None
    assert _declared_directory(multi_path, {}) == "env"

    # Legacy shortened lookup flattens declared directory only when inputs=None and fills known context.
    assert resolve_slot_path(env_path) == "architecture/00-system-views/04-deployment/environments/uml-deployment-diagram.md"
    assert resolve_slot_path(multi_path, context="orders") == "architecture/00-system-views/04-deployment/environments/orders.md"
    assert resolve_slot_path(other_dir) == other_dir

    skeleton = {"global": {"bands": [{"id": "00-system-views", "path": "00-system-views/", "slots": [
        {"path": "00-system-views/04-deployment/environments/{env}/uml-deployment-diagram.md", "band": "00-system-views", "cardinality": "per_environment"}
    ]}]}}
    inputs_with_env = PlanInputs([], skeleton, {}, [], ["orders"], {}, "standard", variants={"env": ["prod", "staging"]})
    assert resolve_slot_path(env_path, inputs_with_env) == env_path

    # Multi-placeholder expansion resolves {env} via variants and {context} via planning inputs.
    plan = SolvedPlan()
    frame = {
        "kind": "task",
        "skill_id": "deploy-task",
        "required_outputs": [{"path": multi_path, "page_class": "diagram"}],
    }
    _solve_task_frame(frame, inputs_with_env, plan)
    assert [n["path"] for n in plan.nodes] == [
        "architecture/00-system-views/04-deployment/environments/prod/orders.md",
        "architecture/00-system-views/04-deployment/environments/staging/orders.md",
    ]

    # Explicit variant_key is preserved when declared alongside a directory parameter.
    plan_custom = SolvedPlan()
    inputs_custom = PlanInputs([], skeleton, {}, [], ["orders"], {}, "standard", variants={"deploy_env": ["qa"]})
    expanded = _task_variants({"path": env_path, "variant_key": "deploy_env"}, inputs_custom, plan_custom)
    assert [row["path"] for row in expanded] == [
        "architecture/00-system-views/04-deployment/environments/qa/uml-deployment-diagram.md"
    ]

    # Missing variant values skip cleanly with reason "no variant values".
    plan_missing = SolvedPlan()
    inputs_missing = PlanInputs([], skeleton, {}, [], ["orders"], {}, "standard", variants={})
    assert _task_variants({"path": env_path}, inputs_missing, plan_missing) == []
    assert plan_missing.skipped == [{"source": "env", "path": env_path, "reason": "no variant values"}]

    # Conflicting variant expansion fails closed with ERR-VARIANT-CONFLICT.
    plan_conflict = SolvedPlan()
    conflict_frame = {
        "kind": "task",
        "skill_id": "deploy-task",
        "required_outputs": [
            {"path": env_path, "page_class": "diagram"},
            {"path": "architecture/00-system-views/04-deployment/environments/prod/uml-deployment-diagram.md", "page_class": "diagram"},
        ],
    }
    with pytest.raises(SchemaError) as exc:
        _solve_task_frame(conflict_frame, inputs_with_env, plan_conflict)
    assert exc.value.code == "ERR-VARIANT-CONFLICT"


def test_resolve_slot_for_node_multi_placeholder_variants_conflicts_and_legacy() -> None:
    env_slot = {
        "path": "architecture/00-system-views/04-deployment/environments/{env}/uml-deployment-diagram.md",
        "page_class": "diagram",
        "template": "output-template-diagram.md",
    }
    multi_slot = {
        "path": "architecture/00-system-views/04-deployment/environments/{env}/{context}.md",
        "page_class": "diagram",
        "template": "output-template-diagram.md",
    }
    unknown_multi_slot = {
        "path": "architecture/00-system-views/04-deployment/environments/{env}/{other}.md",
        "page_class": "diagram",
        "template": "output-template-diagram.md",
    }
    other_dir_slot = {
        "path": "architecture/00-system-views/04-deployment/other-dir/{env}/diagram.md",
        "page_class": "diagram",
        "template": "output-template-diagram.md",
    }
    derived = {
        "skeleton": {
            "global": {
                "bands": [
                    {
                        "id": "00-system-views",
                        "path": "00-system-views/",
                        "slots": [
                            {
                                "path": "00-system-views/04-deployment/environments/{env}/uml-deployment-diagram.md",
                                "band": "00-system-views",
                                "cardinality": "per_environment",
                            },
                            {
                                "path": "00-system-views/api/{context}/{variant}/spec.md",
                                "band": "00-system-views",
                                "page_class": "api_contract",
                                "template": "output-template-api-contract.md",
                            },
                        ],
                    }
                ]
            },
            "tasks": {
                "task:deploy/env": {"skill_id": "deploy-env", "outputs": [env_slot]},
                "task:deploy/multi": {"skill_id": "deploy-multi", "outputs": [multi_slot]},
                "task:deploy/unknown": {"skill_id": "deploy-unknown", "outputs": [unknown_multi_slot]},
                "task:deploy/other": {"skill_id": "deploy-other", "outputs": [other_dir_slot]},
                "task:deploy/conflict": {
                    "skill_id": "deploy-conflict",
                    "outputs": [
                        {"path": "architecture/00-system-views/api/{variant}/spec.md", "page_class": "api_contract", "template": "a.md"},
                        {"path": "architecture/00-system-views/api/v1/spec.md", "page_class": "api_contract", "template": "b.md"},
                    ],
                },
            },
            "domains": {
                "domain:08-api/api-architect": {
                    "skill_id": "api-architect",
                    "owns_root": "architecture/02-domains/08-api/{submodule}/api-architect/",
                    "slots": [{"path": "api/{variant}/spec.md", "page_class": "api_contract", "template": "output-template-api-contract.md"}],
                    "output_modules": [{"path": "api/{variant}/spec.md", "page_class": "api_contract", "template": "output-template-api-contract.md"}],
                }
            },
        }
    }

    # Skeleton slot with {context} and {variant}
    skel_match = resolve_slot_for_node(
        derived,
        page_class="api_contract",
        leaf_skill_id=None,
        rel_path="architecture/00-system-views/api/orders/v2/spec.md",
        node={"source": "skeleton", "variant": "v2"},
        source="skeleton",
        catalog_leaf_ids={},
    )
    assert skel_match["template"] == "output-template-api-contract.md"

    # Legacy shortened path matches only when node has no variant
    legacy = resolve_slot_for_node(
        derived,
        page_class="diagram",
        leaf_skill_id="deploy-env",
        rel_path="architecture/00-system-views/04-deployment/environments/uml-deployment-diagram.md",
        node={},
        source="task",
        catalog_leaf_ids={},
    )
    assert legacy == env_slot
    with pytest.raises(BridgeError):
        resolve_slot_for_node(
            derived,
            page_class="diagram",
            leaf_skill_id="deploy-env",
            rel_path="architecture/00-system-views/04-deployment/environments/uml-deployment-diagram.md",
            node={"variant": "prod"},
            source="task",
            catalog_leaf_ids={},
        )

    # Multi-placeholder {env} + {context} resolves using node variant and context
    matched_multi = resolve_slot_for_node(
        derived,
        page_class="diagram",
        leaf_skill_id="deploy-multi",
        rel_path="architecture/00-system-views/04-deployment/environments/prod/orders.md",
        node={"variant": "prod", "context": "orders"},
        source="task",
        catalog_leaf_ids={},
    )
    assert matched_multi == multi_slot

    # Unknown secondary placeholder is never blindly replaced by variant
    with pytest.raises(BridgeError):
        resolve_slot_for_node(
            derived,
            page_class="diagram",
            leaf_skill_id="deploy-unknown",
            rel_path="architecture/00-system-views/04-deployment/environments/prod/prod.md",
            node={"variant": "prod"},
            source="task",
            catalog_leaf_ids={},
        )

    # Different undeclared directory is rejected
    with pytest.raises(BridgeError):
        resolve_slot_for_node(
            derived,
            page_class="diagram",
            leaf_skill_id="deploy-other",
            rel_path="architecture/00-system-views/04-deployment/other-dir/prod/diagram.md",
            node={"variant": "prod"},
            source="task",
            catalog_leaf_ids={},
        )

    # Conflicting slots matching the same rel_path fail closed
    with pytest.raises(BridgeError):
        resolve_slot_for_node(
            derived,
            page_class="api_contract",
            leaf_skill_id="deploy-conflict",
            rel_path="architecture/00-system-views/api/v1/spec.md",
            node={"variant": "v1"},
            source="task",
            catalog_leaf_ids={},
        )

    # owns_root with {submodule} + {variant} resolves without false conflict between slots and output_modules
    dom_match = resolve_slot_for_node(
        derived,
        page_class="api_contract",
        leaf_skill_id="api-architect",
        rel_path="architecture/02-domains/08-api/orders/api-architect/api/v2/spec.md",
        node={"variant": "v2", "context": "orders"},
        source="frame",
        catalog_leaf_ids={},
    )
    assert dom_match["template"] == "output-template-api-contract.md"
