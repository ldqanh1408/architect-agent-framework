"""Tests for P12-02 context broker caps, over-cap pointer prompt refusals, and per-wave budget reporting."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from architect_framework.application.fsm.run_fsm import RunFSM
from architect_framework.application.kernel.context_broker import (
    CONTEXT_TOKEN_BUDGET,
    MAX_SECTIONS_PER_PACK,
    SkillContextBroker,
)
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.kernel.lease_manager import LeaseManager
from architect_framework.application.orchestrator import UltraThinLeader
from architect_framework.application.stages.stage3_envelope import (
    MAX_SUBAGENT_PROMPT_CHARS,
    assemble_envelope,
    pointer_prompt_for_job,
    validate_pointer_prompt,
)
from architect_framework.application.stages.stage3_pointer_prompt import build_pointer_prompt
from architect_framework.application.stages.stage3_wave import (
    MAX_PAGES_PER_BATCH,
    Stage3WaveAuthoringService,
)
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import SchemaError
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.security.secret_scanner import SecretScanner
from architect_framework.interfaces.mcp.server import ArchitectMcpServer
from tests.frame_support import pipeline_skill_fixture

ROOT = Path(__file__).resolve().parents[1]


def _make_wave_service(
    ws: Path,
    *,
    max_parallel: int | None = None,
    harness_id: str | None = "dsh",
    frame_catalog=None,
    asset_resolver=None,
) -> Stage3WaveAuthoringService:
    scanner = SecretScanner()
    service = Stage3WaveAuthoringService(
        ws,
        lease_mgr=LeaseManager(KeyProvider.get_run_key()),
        contracts_repo=ContractRepository(ROOT),
        context_broker=SkillContextBroker(scanner=scanner),
        asset_resolver=asset_resolver,
        frame_catalog=frame_catalog,
        harness_id=harness_id,
        max_parallel=max_parallel,
    )
    service.resolve_template_identity = lambda *a, **kw: "output-template-overview.md"  # type: ignore[method-assign]
    return service


def _write_minimal_ledger(ws: Path, clauses: list[dict[str, object]]) -> None:
    ledger = layout_for(ws).path("canonical_ledger")
    ledger.parent.mkdir(parents=True, exist_ok=True)
    ledger.write_text(json.dumps({"normative_clauses": clauses}, indent=2), encoding="utf-8")


def _sample_node(path: str, *, depends_on: list[str] | None = None) -> dict[str, object]:
    return {
        "path": path,
        "owner_skill": "system-architect-agent",
        "page_class": "overview",
        "source": "skeleton",
        "context": "orders",
        "depends_on": list(depends_on or []),
    }


def test_context_broker_enforces_token_and_section_caps(tmp_path: Path) -> None:
    """SkillContextBroker refuses explicit limit+1 budgets and omits excess sections at runtime."""
    assert CONTEXT_TOKEN_BUDGET == 8000
    assert MAX_SECTIONS_PER_PACK == 24
    broker = SkillContextBroker(scanner=SecretScanner())
    assert broker.default_token_budget() == CONTEXT_TOKEN_BUDGET

    doc = tmp_path / "guide.md"
    sections_md = "\n\n".join(f"## Topic {i}\nBody line for topic {i}." for i in range(1, MAX_SECTIONS_PER_PACK + 2))
    doc.write_text(sections_md, encoding="utf-8")

    with pytest.raises(SchemaError) as over_budget:
        broker.compose_pack("job-1", "system-architect-agent", {"guide": doc}, ["topic"], token_budget=CONTEXT_TOKEN_BUDGET + 1)
    assert over_budget.value.code == "ERR-LIMIT-EXCEEDED"

    for bad_budget in (0, -1, True):
        with pytest.raises(SchemaError) as invalid_budget:
            broker.compose_pack("job-1", "system-architect-agent", {"guide": doc}, ["topic"], token_budget=bad_budget)
        assert invalid_budget.value.code == "ERR-LIMIT-EXCEEDED"

    with pytest.raises(SchemaError) as over_sections:
        broker.compose_pack(
            "job-1",
            "system-architect-agent",
            {"guide": doc},
            ["topic"],
            max_sections=MAX_SECTIONS_PER_PACK + 1,
        )
    assert over_sections.value.code == "ERR-LIMIT-EXCEEDED"

    for bad_sections in (0, -1, False):
        with pytest.raises(SchemaError) as invalid_sections:
            broker.compose_pack("job-1", "system-architect-agent", {"guide": doc}, ["topic"], max_sections=bad_sections)
        assert invalid_sections.value.code == "ERR-LIMIT-EXCEEDED"

    capped_pack = broker.compose_pack("job-2", "system-architect-agent", {"guide": doc}, ["topic"])
    assert len(capped_pack.sections) == MAX_SECTIONS_PER_PACK
    assert len(capped_pack.omitted_sections) == 1
    assert "max_sections" in capped_pack.omitted_sections[0]

    huge = tmp_path / "huge.md"
    chunk = "w" * (CONTEXT_TOKEN_BUDGET * 2)  # ~CONTEXT_TOKEN_BUDGET // 2 tokens each
    huge.write_text(f"## Alpha\n{chunk}\n\n## Beta\n{chunk}\n\n## Gamma\n{chunk}\n", encoding="utf-8")
    token_pack = broker.compose_pack("job-3", "system-architect-agent", {"huge": huge}, ["alpha", "beta", "gamma"])
    assert token_pack.budget_limit == CONTEXT_TOKEN_BUDGET
    assert token_pack.total_tokens <= CONTEXT_TOKEN_BUDGET
    assert len(token_pack.sections) == 2
    assert len(token_pack.omitted_sections) == 1


def test_assemble_envelope_enforces_budget_cap_and_reports_usage(tmp_path: Path) -> None:
    """assemble_envelope refuses budget > CONTEXT_TOKEN_BUDGET and returns a typed budget_report."""
    node = _sample_node("architecture/orders.md")
    clauses = [
        {"clause_id": "CL-OWN", "summary": "Owned requirement " + ("a" * 80), "context_slug": "orders"},
        {"clause_id": "CL-REF", "summary": "Reference requirement " + ("b" * 80), "context_slug": "billing"},
    ]

    with pytest.raises(SchemaError) as exc:
        assemble_envelope(
            job_id="wave--w1--job-00",
            node=node,
            template_identity="output-template-overview.md",
            write_scopes=["architecture/orders.md"],
            clauses=clauses,
            frame_contract="contract: ok",
            budget=CONTEXT_TOKEN_BUDGET + 1,
        )
    assert exc.value.code == "ERR-LIMIT-EXCEEDED"

    for invalid in (0, -5, True):
        with pytest.raises(SchemaError) as bad:
            assemble_envelope(
                job_id="wave--w1--job-00",
                node=node,
                template_identity="output-template-overview.md",
                write_scopes=["architecture/orders.md"],
                clauses=clauses,
                frame_contract=None,
                budget=invalid,
            )
        assert bad.value.code == "ERR-LIMIT-EXCEEDED"

    # Tight budget: oversized frame_contract omitted; owned clause kept; non-owned ref omitted with pointer
    env = assemble_envelope(
        job_id="wave--w1--job-00",
        node=node,
        template_identity="output-template-overview.md",
        write_scopes=["architecture/orders.md"],
        clauses=[clauses[0]],
        reference_clauses=[clauses[1]],
        owned_clause_ids=["CL-OWN"],
        frame_contract="k: " + ("z" * 400),
        budget=50,
    )
    assert env["frame_contract"] is None
    assert env["token_budget"] == 50
    assert env["omitted_sources"] == 1
    assert env["sources"][0]["clause_id"] == "CL-OWN"
    report = env["budget_report"]
    assert report["token_budget"] == 50
    assert report["tokens_used"] == env["tokens"]
    assert report["omitted_source_count"] == 1
    assert report["frame_contract_included"] is False
    assert isinstance(report["utilization_ratio"], float)
    assert isinstance(report["within_budget"], bool)


def test_over_cap_pointer_prompt_refused_across_dispatch_callers(tmp_path: Path) -> None:
    """AC1: Over-cap prompts (521+ chars) fail closed with ERR-LIMIT-EXCEEDED in builders and dispatch callers."""
    ws = tmp_path / "ws"
    (ws / "docs").mkdir(parents=True)
    (ws / "docs" / "orders.md").write_text("# Orders\nEscrow ledger invariant.\n", encoding="utf-8")

    # 1. Direct pointer helpers at 520 pass, 521 fail
    sample = build_pointer_prompt("w1-00", "sig-" + ("a" * 32), ".aaf/jobs/w1-00/task_envelope.json")
    pad = MAX_SUBAGENT_PROMPT_CHARS - len(sample)
    exact_id = "w1-00-" + ("x" * (pad - 1))
    at_cap = build_pointer_prompt(exact_id, "sig-" + ("a" * 32), ".aaf/jobs/w1-00/task_envelope.json")
    assert len(at_cap) == MAX_SUBAGENT_PROMPT_CHARS
    assert validate_pointer_prompt(at_cap) == at_cap

    with pytest.raises(SchemaError) as over_build:
        build_pointer_prompt(exact_id + "y", "sig-" + ("a" * 32), ".aaf/jobs/w1-00/task_envelope.json")
    assert over_build.value.code == "ERR-LIMIT-EXCEEDED"

    with pytest.raises(SchemaError) as over_job:
        pointer_prompt_for_job(layout_for(ws), exact_id + "y", "sig-" + ("a" * 32))
    assert over_job.value.code == "ERR-LIMIT-EXCEEDED"

    with pipeline_skill_fixture(ws) as (fc, resolver):
        # 2. UltraThinLeader._dispatch enforces <= 520 pointer brief and refuses oversized lease
        server = ArchitectMcpServer(ws, contracts_dir=ROOT / "contracts", harness="dsh")
        fsm = RunFSM(ROOT / "contracts", ws)
        fsm.current_state = "STAGE2_AWAITING_TREE_APPROVAL"
        leader = UltraThinLeader(fsm, plan_approved=lambda: True, harness_id="dsh")
        leader.lease_factory = server.run_service.lease_for_job
        valid_env = leader._dispatch("STAGE2_AWAITING_TREE_APPROVAL")
        assert valid_env.subagent_prompt is not None
        assert len(valid_env.subagent_prompt) <= MAX_SUBAGENT_PROMPT_CHARS

        leader.lease_factory = lambda _job: {"signature": "tok-" + ("k" * MAX_SUBAGENT_PROMPT_CHARS)}
        with pytest.raises(SchemaError) as over_leader:
            leader._dispatch("STAGE2_AWAITING_TREE_APPROVAL")
        assert over_leader.value.code == "ERR-LIMIT-EXCEEDED"

        # 3. Stage3WaveAuthoringService.host_dispatch refuses oversized pointer prompt
        service = _make_wave_service(ws, frame_catalog=fc, asset_resolver=resolver)
        service.resolve_template_identity = lambda *a, **kw: "output-template-overview.md"  # type: ignore[method-assign]
        jobs = service.prepare_wave("run-over-1", "w1", [_sample_node("architecture/index.md")])
        huge_sig = "sig-" + ("q" * MAX_SUBAGENT_PROMPT_CHARS)
        oversized_ticket = SimpleNamespace(
            **{**jobs[0].lease_ticket.__dict__, "signature": huge_sig}
        )
        oversized_job = SimpleNamespace(
            **{**jobs[0].__dict__, "lease_ticket": oversized_ticket}
        )
        with pytest.raises(SchemaError) as over_wave:
            service.host_dispatch([oversized_job])  # type: ignore[list-item]
        assert over_wave.value.code == "ERR-LIMIT-EXCEEDED"


def test_wave_batch_cap_and_per_wave_budget_reporting(tmp_path: Path) -> None:
    """Per-wave budget report tracks tokens, prompt chars, and batch caps in memory and across service restarts."""
    ws = tmp_path / "ws_wave"
    (ws / "docs").mkdir(parents=True)
    (ws / "docs" / "spec.md").write_text("# Spec\nOrders specification.\n", encoding="utf-8")
    _write_minimal_ledger(
        ws,
        [
            {"clause_id": "CL-001", "summary": "Orders must validate escrow before settlement.", "context_slug": "orders"},
            {"clause_id": "CL-002", "summary": "Payments must remain idempotent across retries.", "context_slug": "billing"},
        ],
    )

    with pipeline_skill_fixture(ws) as (fc, resolver):
        # coordinate_wave_batches caps at MAX_PAGES_PER_BATCH even if host max_parallel=8
        service = _make_wave_service(ws, max_parallel=8, frame_catalog=fc, asset_resolver=resolver)
        preview = {
            "nodes": [_sample_node(f"architecture/page-{i}.md") for i in range(MAX_PAGES_PER_BATCH + 1)]
        }
        preview_path = service.aaf_dir / "tree-preview.json"
        preview_path.parent.mkdir(parents=True, exist_ok=True)
        preview_path.write_text(json.dumps(preview, indent=2), encoding="utf-8")

        planned_waves = service.coordinate_wave_batches("run-wave-rep")
        assert len(planned_waves) == 2
        assert [len(w["pages"]) for w in planned_waves] == [MAX_PAGES_PER_BATCH, 1]

        # Refusing 5 pages in prepare_wave leaves no orphaned job dirs for rejected wave
        with pytest.raises(SchemaError) as over_prep:
            service.prepare_wave("run-wave-rep", "w-too-big", [_sample_node(f"architecture/p{i}.md") for i in range(MAX_PAGES_PER_BATCH + 1)])
        assert over_prep.value.code == "ERR-LIMIT-EXCEEDED"
        assert list(service.jobs_dir.glob("wave--w-too-big*")) == []

        # Prepare two valid waves and dispatch them
        w1_jobs = service.prepare_wave(
            "run-wave-rep",
            "w1",
            [_sample_node("architecture/orders-a.md"), _sample_node("architecture/orders-b.md")],
            prompt="Author overview pages from ledger.",
        )
        w2_jobs = service.prepare_wave(
            "run-wave-rep",
            "w2",
            [_sample_node("architecture/orders-c.md")],
        )
        service.host_dispatch(w1_jobs)
        service.host_dispatch(w2_jobs)

        w1_report = service.wave_budget_report("w1")
        assert w1_report["wave_id"] == "w1"
        assert w1_report["job_count"] == 2
        assert w1_report["max_pages_per_batch"] == MAX_PAGES_PER_BATCH
        assert w1_report["token_budget"] == CONTEXT_TOKEN_BUDGET
        assert w1_report["total_tokens"] > 0
        assert w1_report["max_prompt_chars"] is not None
        assert w1_report["max_prompt_chars"] <= MAX_SUBAGENT_PROMPT_CHARS
        assert w1_report["max_subagent_prompt_chars"] == MAX_SUBAGENT_PROMPT_CHARS
        assert w1_report["within_budget"] is True
        assert len(w1_report["jobs"]) == 2
        assert all(j["prompt_chars"] <= MAX_SUBAGENT_PROMPT_CHARS for j in w1_report["jobs"])

        full_report = service.wave_budget_report()
        assert set(full_report["waves"].keys()) == {"w1", "w2"}
        assert full_report["summary"]["wave_count"] == 2
        assert full_report["summary"]["job_count"] == 3
        assert full_report["summary"]["within_budget"] is True

        # Fresh service instance reconstructs identical per-wave counts from persisted envelopes
        reloaded = _make_wave_service(ws, max_parallel=8, frame_catalog=fc, asset_resolver=resolver)
        reloaded_w1 = reloaded.wave_budget_report("w1")
        assert reloaded_w1["job_count"] == w1_report["job_count"]
        assert reloaded_w1["total_tokens"] == w1_report["total_tokens"]
        assert reloaded_w1["within_budget"] is True
        assert reloaded.wave_budget_report()["summary"]["job_count"] == 3
