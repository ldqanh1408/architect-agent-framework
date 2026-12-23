"""Operational defaults and workspace paths follow the bound framework contracts."""

from pathlib import Path
from unittest.mock import Mock

import pytest

from architect_framework.application import ports
from architect_framework.application.kernel.context_broker import SkillContextBroker
from architect_framework.application.kernel.lease_store import LEASE_MAX_TOTAL_S, LeaseStore
from architect_framework.application.runtime_defaults import setting
from architect_framework.application.stages.stage1_audit import Stage1Audit
from architect_framework.application.stages.stage1_coverage import coverage_policy
from architect_framework.application.stages.stage1_harvest import Stage1HarvestService
from architect_framework.application.stages.stage2_allocation import rebalance_allocations, replication_cap
from architect_framework.application.stages.stage2_clause_alloc import (
    allocate_clauses_to_plan,
    page_accepts_category,
    replication_cap_for,
)
from architect_framework.interfaces.mcp.http_limits import MAX_CALL_BYTES, MAX_PAGE_BYTES, MAX_PAGES_PER_CALL


def _rebound_repo(original, overrides: dict) -> Mock:
    repo = Mock()
    repo.load.side_effect = lambda name: overrides[name] if name in overrides else original.load(name)
    repo.load_file.side_effect = original.load_file
    repo.violations_against.side_effect = original.violations_against
    return repo


def test_rebound_defaults_and_layout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    original = ports.get_contract_repo()
    spec = original.load("workspace-layout")
    spec["aaf_root"] = ".control"
    spec["paths"]["canonical_ledger"] = "other.json"
    defaults = dict(original.load("runtime-defaults"), context_token_budget=42, coverage_pass_threshold=0.9, lease_ttl_s=10)
    repo = _rebound_repo(original, {"workspace-layout": spec, "runtime-defaults": defaults})
    monkeypatch.setattr(ports, "get_contract_repo", lambda: repo)
    harvest = Stage1HarvestService(tmp_path)
    audit = Stage1Audit(tmp_path, harvest.aaf_dir, contracts_repo=repo)
    assert harvest.ledger_file == audit.ledger_file == tmp_path / ".control" / "other.json"
    assert SkillContextBroker.default_token_budget() == 42
    assert coverage_policy()["pass_threshold"] == 0.9
    assert LeaseStore(tmp_path).ttl_s == 10


@pytest.mark.parametrize(("pages", "expected"), [(0, 0), (1, 3), (60, 3), (61, 4)])
def test_replication_cap_boundaries_shared_across_both_allocators(pages: int, expected: int) -> None:
    assert replication_cap(pages) == expected
    assert replication_cap_for(pages) == expected
    nodes = [{"path": f"architecture/p{i:03d}.md", "page_class": "overview", "context": "orders"} for i in range(pages)]
    if pages == 0:
        _, reb = rebalance_allocations([], [{"clause_id": "CL-1", "context": "orders"}])
        assert reb["replication_cap"] == 0
        alloc = allocate_clauses_to_plan([], [])
        assert alloc["replication_cap"] == 0
    else:
        _, reb = rebalance_allocations(nodes, [{"clause_id": "CL-1", "context": "orders"}])
        alloc = allocate_clauses_to_plan(nodes, [{"clause_id": "CL-1", "context_slug": "orders", "category": "functional"}])
        assert reb["replication_cap"] == expected
        assert alloc["replication_cap"] == expected
        assert len(reb["by_clause"]["CL-1"]) <= expected
        assert len(alloc["by_clause"]["CL-1"]) <= expected


def test_rebound_runtime_defaults_affect_allocators_and_category_policy_after_import() -> None:
    original = ports.get_contract_repo()
    defaults = dict(
        original.load("runtime-defaults"),
        clauses_per_page=2,
        replication_cap_floor=1,
        replication_cap_ratio=0.10,
        category_aliases={"integration/event": "integration_event", "custom/alias": "functional"},
        clause_form_restrictions={"integration_event": {"api_contract": ["custom_async"]}},
    )
    repo = _rebound_repo(original, {"runtime-defaults": defaults})
    prev = ports.bind_ports(contract_repo=repo)
    try:
        assert replication_cap(0) == 0
        assert replication_cap(1) == 1
        assert replication_cap(10) == 1
        assert replication_cap(11) == 2

        nodes = [
            {"path": "architecture/a.md", "page_class": "overview", "context": "orders"},
            {"path": "architecture/b.md", "page_class": "overview", "context": "orders"},
        ]
        clauses = [{"clause_id": f"CL-{i}", "context_slug": "orders", "category": "custom/alias"} for i in range(3)]

        reb_nodes, reb = rebalance_allocations(nodes, [{"clause_id": f"CL-{i}", "context": "orders"} for i in range(3)])
        assert reb["max_clauses_per_page"] == 2
        assert reb["replication_cap"] == 1
        assert all(len(n["clause_ids"]) <= 2 for n in reb_nodes)

        alloc = allocate_clauses_to_plan(nodes, clauses)
        assert alloc["max_items_per_page"] == 2
        assert alloc["replication_cap"] == 1
        assert all(len(cids) <= 2 for cids in alloc["by_page"].values())

        assert page_accepts_category({"page_class": "api_contract", "form": "custom_async"}, "integration/event") is True
        assert page_accepts_category({"page_class": "api_contract", "form": "async_event"}, "integration/event") is False
    finally:
        ports.bind_ports(contract_repo=prev.get("contract_repo"))


@pytest.mark.parametrize(("name", "limit"), [
    ("context_token_budget", 8000), ("max_sections_per_pack", 24), ("max_pages_per_batch", 4),
    ("coverage_pass_threshold", 1), ("lease_ttl_s", 600), ("codegraph_init_timeout_s", 900),
    ("codegraph_version_timeout_s", 60), ("acl_timeout_s", 20), ("binary_pass_threshold", 1),
])
def test_operational_bounds(name: str, limit: int) -> None:
    assert setting(name, limit) == limit
    for invalid in (0, True, float("nan"), limit + 1):
        with pytest.raises(ValueError):
            setting(name, invalid)


def test_rebound_defaults_cannot_relax_safety_ceilings_or_http_limits(tmp_path: Path) -> None:
    original = ports.get_contract_repo()
    for key, over in (
        ("lease_ttl_s", 601),
        ("acl_timeout_s", 21),
        ("codegraph_init_timeout_s", 901),
        ("codegraph_version_timeout_s", 61),
        ("context_token_budget", 8001),
        ("max_pages_per_batch", 5),
    ):
        defaults = dict(original.load("runtime-defaults"), **{key: over})
        repo = _rebound_repo(original, {"runtime-defaults": defaults})
        prev = ports.bind_ports(contract_repo=repo)
        try:
            with pytest.raises(ValueError):
                setting(key)
        finally:
            ports.bind_ports(contract_repo=prev.get("contract_repo"))

    # Hard security caps remain fixed outside runtime-defaults.yml.
    with pytest.raises(ValueError):
        LeaseStore(tmp_path, max_total_s=LEASE_MAX_TOTAL_S + 1)
    assert (MAX_PAGE_BYTES, MAX_CALL_BYTES, MAX_PAGES_PER_CALL) == (262_144, 2_097_152, 512)
