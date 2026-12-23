"""P05-10 / M12-09: pipeline policy budgets live as constants in lease_store and stage4_lineage; a stop revokes leases."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import yaml

from architect_framework.application.fsm.run_fsm import RunFSM
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.kernel.lease_manager import LeaseManager
from architect_framework.application.kernel.lease_store import LEASE_MAX_TOTAL_S, LEASE_TTL_S, LeaseStore
from architect_framework.application.stages.stage4_lineage import MAX_HEAL_ROUNDS, CriticLineage
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.interfaces.runtime_config import runtime_configuration

ROOT = Path(__file__).resolve().parents[1]


def test_pipeline_policy_constants_and_contract_absent() -> None:
    assert not (ROOT / "contracts" / "pipeline-policy.yml").exists()
    repo = ContractRepository(ROOT)
    assert "pipeline-policy" not in repo.ids()
    schema = json.loads((ROOT / "contracts" / "schemas" / "policy.schema.json").read_text(encoding="utf-8"))
    assert "pipeline-policy" not in schema.get("$defs", {})
    assert LEASE_TTL_S == 600
    assert LEASE_MAX_TOTAL_S == 3600
    assert MAX_HEAL_ROUNDS == 3


def test_lease_and_critic_budgets_enforced_from_constants(tmp_path: Path) -> None:
    store = LeaseStore(tmp_path)
    assert store.ttl_s == float(LEASE_TTL_S)
    assert store.max_total_s == float(LEASE_MAX_TOTAL_S)
    lineage = CriticLineage(tmp_path, contracts_repo=ContractRepository(ROOT))
    assert lineage.budget() == MAX_HEAL_ROUNDS
    cfg = runtime_configuration(tmp_path, ROOT, {}, home=tmp_path / "_no_user_home")
    row = next(r for r in cfg["settings"] if r["setting"] == "limits.lease_ttl_s")
    assert row["value"] == LEASE_TTL_S
    assert row["origin"] == "contract"


def test_the_transition_log_keeps_as_many_entries_as_the_contract_says() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        contracts = Path(tmp) / "contracts"
        contracts.mkdir()
        fsm_doc = yaml.safe_load((ROOT / "contracts" / "pipeline-fsm.yml").read_text(encoding="utf-8"))
        fsm_doc["transition_log_max_entries"] = 2
        (contracts / "pipeline-fsm.yml").write_text(yaml.safe_dump(fsm_doc), encoding="utf-8")
        fsm = RunFSM(contracts, Path(tmp) / "ws")
        for target in ("STAGE0_PROBING", "STAGE1_HARVESTING", "STAGE2_TREE_PROPOSED", "STAGE2_AWAITING_TREE_APPROVAL"):
            fsm.transition_to(target, "t", expected_version=fsm.state_version)
        state = json.loads((Path(tmp) / "ws" / ".aaf" / "pipeline-state.json").read_text(encoding="utf-8"))
        assert [e["to"] for e in state["transition_log"]] == ["STAGE2_TREE_PROPOSED", "STAGE2_AWAITING_TREE_APPROVAL"]


def test_a_stop_during_authoring_leaves_no_valid_lease() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        manager = LeaseManager(KeyProvider.get_run_key(), store=LeaseStore(Path(tmp)))
        manager.mint_lease("r-1", "job-a", "writer", "", ["architecture/**"])
        manager.mint_lease("r-1", "job-b", "writer", "", ["architecture/**"])
        assert manager.active_lease_count() == 2
        assert manager.revoke_all() == 2
        assert manager.active_lease_count() == 0


def test_no_pipeline_policy_references_in_contracts_or_recovery_doc() -> None:
    contract_hits = [
        str(path.relative_to(ROOT))
        for path in sorted((ROOT / "contracts").rglob("*"))
        if path.is_file() and "pipeline-policy.yml" in path.read_text(encoding="utf-8", errors="ignore")
    ]
    assert contract_hits == [], f"stale pipeline-policy.yml references in contracts/: {contract_hits}"

    recovery_text = (ROOT / "docs" / "operator" / "RECOVERY.md").read_text(encoding="utf-8")
    assert "pipeline-policy" not in recovery_text

    raw_catalog = (ROOT / "contracts" / "error-catalog.yml").read_bytes()
    assert b"\n" in raw_catalog
    has_crlf = b"\r\n" in raw_catalog
    has_bare_lf = b"\n" in raw_catalog.replace(b"\r\n", b"")
    assert has_crlf != has_bare_lf, "contracts/error-catalog.yml must have consistent LF or CRLF line endings"

