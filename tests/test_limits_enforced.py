"""S12.1 #12 budget & limit enforcement tests: every named limit next to its reader refused at limit + 1."""

from __future__ import annotations

from pathlib import Path

import pytest

from architect_framework.application.kernel.context_broker import (
    CONTEXT_TOKEN_BUDGET,
    MAX_SECTIONS_PER_PACK,
    SkillContextBroker,
)
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.kernel.lease_manager import LeaseManager
from architect_framework.application.kernel.lease_store import LEASE_MAX_TOTAL_S, LEASE_TTL_S, LeaseStore
from architect_framework.application.stages.stage0_clarification import Stage0Clarification
from architect_framework.application.stages.stage0_scanner import SourceInventoryScanner
from architect_framework.application.stages.stage2_allocation import MAX_CLAUSES_PER_PAGE, rebalance_allocations
from architect_framework.application.stages.stage3_envelope import MAX_SUBAGENT_PROMPT_CHARS, assemble_envelope
from architect_framework.application.stages.stage3_pointer_prompt import (
    build_pointer_prompt,
    pointer_prompt_for_job,
    validate_pointer_prompt,
)
from architect_framework.application.stages.stage3_wave import MAX_PAGES_PER_BATCH, Stage3WaveAuthoringService
from architect_framework.application.stages.stage4_lineage import MAX_EXTRA_ROUNDS, MAX_HEAL_ROUNDS, CriticLineage
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import LeaseError, PipelineError, SchemaError, SecurityError
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.security.secret_scanner import SecretScanner
from architect_framework.interfaces.mcp.http_limits import MAX_CALL_BYTES, MAX_PAGE_BYTES, MAX_PAGES_PER_CALL
from architect_framework.interfaces.mcp.server import ArchitectMcpServer
from architect_framework.interfaces.mcp.tools_jobs_checks import step07_check_sizes
from tests.frame_support import pipeline_skill_fixture

ROOT = Path(__file__).resolve().parents[1]


def _make_wave_service(
    ws: Path,
    *,
    max_parallel: int = 8,
    frame_catalog=None,
    asset_resolver=None,
) -> Stage3WaveAuthoringService:
    service = Stage3WaveAuthoringService(
        ws,
        lease_mgr=LeaseManager(KeyProvider.get_run_key()),
        contracts_repo=ContractRepository(ROOT),
        context_broker=SkillContextBroker(scanner=SecretScanner()),
        asset_resolver=asset_resolver,
        frame_catalog=frame_catalog,
        harness_id="dsh",
        max_parallel=max_parallel,
    )
    service.resolve_template_identity = lambda *a, **kw: "output-template-overview.md"  # type: ignore[method-assign]
    return service


def test_s12_budget_constants_live_next_to_readers_without_shared_limits_module() -> None:
    """SPEC_15 S15.9 & S12.1 #12: no shared limits module; each constant lives next to its reader."""
    assert not (ROOT / "architect_framework" / "domain" / "models" / "limits.py").exists()
    assert MAX_SUBAGENT_PROMPT_CHARS == 520
    assert MAX_PAGES_PER_BATCH == 4
    assert CONTEXT_TOKEN_BUDGET == 8000
    assert MAX_SECTIONS_PER_PACK == 24
    assert MAX_PAGE_BYTES == 262_144
    assert MAX_CALL_BYTES == 2_097_152
    assert MAX_PAGES_PER_CALL == 512
    assert MAX_CLAUSES_PER_PAGE == 18
    assert MAX_HEAL_ROUNDS == 3
    assert MAX_EXTRA_ROUNDS == 1
    assert LEASE_TTL_S == 600
    assert LEASE_MAX_TOTAL_S == 3600


def test_subagent_prompt_chars_refused_at_limit_plus_one(tmp_path: Path) -> None:
    """AC2 / S12.1 #12: MAX_SUBAGENT_PROMPT_CHARS allows 520 chars and refuses 521 chars."""
    lease = {"signature": "s" * 64}
    job_file = ".aaf/jobs/wave--w1--job-00.json"
    baseline = build_pointer_prompt("wave--w1--job-00", lease, job_file)
    exact_job_id = "wave--w1--job-00-" + ("a" * (MAX_SUBAGENT_PROMPT_CHARS - len(baseline) - 1))
    at_limit = build_pointer_prompt(exact_job_id, lease, job_file)
    assert len(at_limit) == MAX_SUBAGENT_PROMPT_CHARS
    assert validate_pointer_prompt(at_limit) == at_limit

    with pytest.raises(SchemaError) as exc_build:
        build_pointer_prompt(exact_job_id + "b", lease, job_file)
    assert exc_build.value.code == "ERR-LIMIT-EXCEEDED"

    with pytest.raises(SchemaError) as exc_val:
        validate_pointer_prompt(at_limit + "!")
    assert exc_val.value.code == "ERR-LIMIT-EXCEEDED"

    ws = tmp_path / "ws_ptr"
    ws.mkdir()
    with pytest.raises(SchemaError) as exc_job:
        pointer_prompt_for_job(layout_for(ws), exact_job_id + "b", lease)
    assert exc_job.value.code == "ERR-LIMIT-EXCEEDED"


def test_pages_per_batch_refused_at_limit_plus_one(tmp_path: Path) -> None:
    """AC2 / S12.1 #12: MAX_PAGES_PER_BATCH allows 4 pages and refuses 5 pages with ERR-LIMIT-EXCEEDED."""
    ws = tmp_path / "ws_batch"
    with pipeline_skill_fixture(ws) as (fc, resolver):
        service = _make_wave_service(ws, max_parallel=8, frame_catalog=fc, asset_resolver=resolver)
        nodes_at_limit = [
            {
                "path": f"architecture/p{i}.md",
                "owner_skill": "system-architect-agent",
                "page_class": "overview",
                "source": "skeleton",
            }
            for i in range(MAX_PAGES_PER_BATCH)
        ]
        jobs_ok = service.prepare_wave("run-limit", "w1", nodes_at_limit)
        assert len(jobs_ok) == MAX_PAGES_PER_BATCH
        dispatched = service.host_dispatch(jobs_ok)
        assert len(dispatched["args"]["args"]["batches"]) == MAX_PAGES_PER_BATCH

        extra_node = {
            "path": f"architecture/p{MAX_PAGES_PER_BATCH}.md",
            "owner_skill": "system-architect-agent",
            "page_class": "overview",
            "source": "skeleton",
        }
        with pytest.raises(SchemaError) as exc_prep:
            service.prepare_wave("run-limit", "w2", [*nodes_at_limit, extra_node])
        assert exc_prep.value.code == "ERR-LIMIT-EXCEEDED"

        # Also test host_dispatch refusing > MAX_PAGES_PER_BATCH jobs sharing one wave_id
        other_wave = service.prepare_wave("run-limit", "w1-dup", [extra_node])
        from dataclasses import replace

        same_wave_extra = replace(other_wave[0], wave_id="w1")
        with pytest.raises(SchemaError) as exc_disp:
            service.host_dispatch([*jobs_ok, same_wave_extra])
        assert exc_disp.value.code == "ERR-LIMIT-EXCEEDED"


def test_context_broker_and_envelope_budgets_refused_at_limit_plus_one(tmp_path: Path) -> None:
    """AC2 / S12.1 #12: CONTEXT_TOKEN_BUDGET and MAX_SECTIONS_PER_PACK enforce exact limit and limit+1."""
    broker = SkillContextBroker(scanner=SecretScanner())
    doc_at_limit = tmp_path / "sections_24.md"
    doc_at_limit.write_text(
        "\n\n".join(f"## Sec {i}\nContent {i}." for i in range(1, MAX_SECTIONS_PER_PACK + 1)),
        encoding="utf-8",
    )
    doc = tmp_path / "sections.md"
    doc.write_text(
        "\n\n".join(f"## Sec {i}\nContent {i}." for i in range(1, MAX_SECTIONS_PER_PACK + 2)),
        encoding="utf-8",
    )

    with pytest.raises(SchemaError) as exc_tok:
        broker.compose_pack("j-tok", "system-architect-agent", {"doc": doc}, ["sec"], token_budget=CONTEXT_TOKEN_BUDGET + 1)
    assert exc_tok.value.code == "ERR-LIMIT-EXCEEDED"

    with pytest.raises(SchemaError) as exc_sec:
        broker.compose_pack("j-sec", "system-architect-agent", {"doc": doc}, ["sec"], max_sections=MAX_SECTIONS_PER_PACK + 1)
    assert exc_sec.value.code == "ERR-LIMIT-EXCEEDED"

    ok_24 = broker.compose_pack(
        "j-ok24",
        "system-architect-agent",
        {"doc": doc_at_limit},
        ["sec"],
        max_sections=MAX_SECTIONS_PER_PACK,
    )
    assert len(ok_24.sections) == MAX_SECTIONS_PER_PACK
    assert ok_24.omitted_sections == []

    capped_25 = broker.compose_pack("j-cap25", "system-architect-agent", {"doc": doc}, ["sec"])
    assert len(capped_25.sections) == MAX_SECTIONS_PER_PACK
    assert len(capped_25.omitted_sections) == 1

    # Token boundary at CONTEXT_TOKEN_BUDGET exact vs +1
    tok_doc = tmp_path / "exact_tokens.md"
    at_budget_text = "t" * (CONTEXT_TOKEN_BUDGET * 4)
    tok_doc.write_text(f"## Exact\n{at_budget_text}\n\n## Overflow\nextra token body\n", encoding="utf-8")
    packed = broker.compose_pack("j-exact", "system-architect-agent", {"tok": tok_doc}, ["exact", "overflow"])
    assert packed.total_tokens == CONTEXT_TOKEN_BUDGET
    assert len(packed.sections) == 1
    assert len(packed.omitted_sections) == 1

    # Envelope refuses budget > CONTEXT_TOKEN_BUDGET
    node = {"path": "architecture/a.md", "owner_skill": "system-architect-agent", "page_class": "overview"}
    env_ok = assemble_envelope(
        job_id="wave--w1--job-00",
        node=node,
        template_identity="output-template-overview.md",
        write_scopes=["architecture/a.md"],
        clauses=[],
        frame_contract=None,
        budget=CONTEXT_TOKEN_BUDGET,
    )
    assert env_ok["budget_report"]["token_budget"] == CONTEXT_TOKEN_BUDGET

    with pytest.raises(SchemaError) as exc_env:
        assemble_envelope(
            job_id="wave--w1--job-00",
            node=node,
            template_identity="output-template-overview.md",
            write_scopes=["architecture/a.md"],
            clauses=[],
            frame_contract=None,
            budget=CONTEXT_TOKEN_BUDGET + 1,
        )
    assert exc_env.value.code == "ERR-LIMIT-EXCEEDED"


def test_http_page_and_call_size_limits_refused_at_limit_plus_one(tmp_path: Path) -> None:
    """AC2 / S12.1 #12: MAX_PAGE_BYTES, MAX_CALL_BYTES, and MAX_PAGES_PER_CALL refuse at limit + 1."""
    ws = tmp_path / "ws_http"
    (ws / "architecture").mkdir(parents=True)
    server = ArchitectMcpServer(str(ws), caller_role="subagent", stage_execution_authority=True)

    # MAX_PAGE_BYTES vs +1
    at_page = {"architecture/ok.md": "x" * MAX_PAGE_BYTES}
    assert step07_check_sizes(at_page, None) == at_page
    server._refuse_unsafe_content(at_page, None)
    with pytest.raises(SecurityError) as exc_page:
        server._refuse_unsafe_content({"architecture/over.md": "x" * (MAX_PAGE_BYTES + 1)}, None)
    assert exc_page.value.code == "ERR-CONTENT-TOO-LARGE"

    # MAX_PAGES_PER_CALL vs +1
    at_count = {f"architecture/p{i}.md": "ok" for i in range(MAX_PAGES_PER_CALL)}
    assert len(step07_check_sizes(at_count, None)) == MAX_PAGES_PER_CALL
    over_count = {**at_count, f"architecture/p{MAX_PAGES_PER_CALL}.md": "ok"}
    with pytest.raises(SecurityError) as exc_count:
        server._refuse_unsafe_content(over_count, None)
    assert exc_count.value.code == "ERR-CONTENT-TOO-LARGE"

    # MAX_CALL_BYTES vs +1
    full_pages = MAX_CALL_BYTES // MAX_PAGE_BYTES
    at_total = {f"architecture/c{i}.md": "x" * MAX_PAGE_BYTES for i in range(full_pages)}
    assert len(step07_check_sizes(at_total, None)) == full_pages
    over_total = {**at_total, "architecture/tail.md": "x"}
    with pytest.raises(SecurityError) as exc_total:
        server._refuse_unsafe_content(over_total, None)
    assert exc_total.value.code == "ERR-CONTENT-TOO-LARGE"


def test_stage0_scanner_source_classification_caps(tmp_path: Path) -> None:
    """AC2 / S12.1 #12: SourceInventoryScanner truncates per-file (64_000) and corpus (1_000_000) bytes."""
    docs = tmp_path / "docs"
    docs.mkdir()
    scanner = SourceInventoryScanner(workspace_root=tmp_path, contracts_repo=None)
    per_file = scanner.max_classification_file_bytes
    total_cap = scanner.max_classification_bytes
    assert per_file == 64_000
    assert total_cap == 1_000_000

    # Create 16 docs, each exceeding per_file by 100 bytes; 16 * 64_000 exceeds 1_000_000
    for idx in range(16):
        (docs / f"doc_{idx:02d}.md").write_text("x" * (per_file + 100), encoding="utf-8")

    inv = scanner.scan()
    assert inv["source_count"] == 16
    corpus = scanner._classification_corpus
    assert corpus.count("x") == total_cap
    # Each file header has no "x" except doc filenames, so verify each chunk stayed <= per_file
    for chunk in corpus.split("\ndocs/doc_"):
        if chunk:
            assert chunk.count("x") <= per_file


def test_clauses_per_page_capped_at_limit_and_spills_at_limit_plus_one() -> None:
    """AC2 / S12.1 #12: MAX_CLAUSES_PER_PAGE keeps 18 clauses on one page and spills the 19th."""
    node = {"path": "architecture/orders.md", "page_class": "detail", "context": "orders"}
    clauses_18 = [{"clause_id": f"CL-{i:03d}", "context": "orders"} for i in range(MAX_CLAUSES_PER_PAGE)]
    allocated_18, report_18 = rebalance_allocations([node], clauses_18)
    assert len(allocated_18) == 1
    assert len(allocated_18[0]["clause_ids"]) == MAX_CLAUSES_PER_PAGE
    assert report_18["overflow_pages"] == []

    clauses_19 = [*clauses_18, {"clause_id": f"CL-{MAX_CLAUSES_PER_PAGE:03d}", "context": "orders"}]
    allocated_19, report_19 = rebalance_allocations([node], clauses_19)
    assert len(allocated_19[0]["clause_ids"]) == MAX_CLAUSES_PER_PAGE
    assert len(report_19["overflow_pages"]) == 1
    assert allocated_19[1]["path"] == "architecture/orders-part-02.md"
    assert len(allocated_19[1]["clause_ids"]) == 1


def test_clarification_questions_per_round_capped_at_limit_plus_one(tmp_path: Path) -> None:
    """AC2 / S12.1 #12: DP-01 clarification_policy.max_questions asks 5 and defers the 6th."""
    ws5 = tmp_path / "ws5"
    clar = Stage0Clarification(ws5, ContractRepository(ROOT))
    max_q = clar.max_questions()
    assert max_q == 5

    # Seed confirmed contexts so pending asks max_q - 1 unknowns + document_language (= 5 total)
    layout_for(ws5).path("source_inventory").parent.mkdir(parents=True, exist_ok=True)
    clar.record_answer("contexts", "none", clar.contexts_subject([]), value=[])

    unknowns_at_cap = [{"id": f"UNK-{i}", "question": f"Question {i}?", "load_bearing": True} for i in range(max_q - 1)]
    plan_5 = clar.pending(None, candidates=[], unknowns=unknowns_at_cap)
    assert len(plan_5.questions) == max_q
    assert plan_5.deferred == []

    # One additional unanswered unknown yields max_q + 1 candidates; the 6th is deferred
    unknowns_over = [*unknowns_at_cap, {"id": f"UNK-{max_q - 1}", "question": "Extra?", "load_bearing": True}]
    ws6 = tmp_path / "ws6"
    plan_6 = Stage0Clarification(ws6, ContractRepository(ROOT))
    layout_for(ws6).path("source_inventory").parent.mkdir(parents=True, exist_ok=True)
    plan_6.record_answer("contexts", "none", plan_6.contexts_subject([]), value=[])
    capped = plan_6.pending(None, candidates=[], unknowns=unknowns_over)
    assert len(capped.questions) == max_q
    assert len(capped.deferred) == 1
    assert f"max_questions={max_q}" in capped.deferred[0]["reason"]


def test_heal_rounds_and_extra_rounds_refused_at_limit_plus_one(tmp_path: Path) -> None:
    """AC2 / S12.1 #12: MAX_HEAL_ROUNDS (3) and MAX_EXTRA_ROUNDS (1) refuse at limit + 1."""
    ws = tmp_path / "ws_heal"
    (ws / "architecture").mkdir(parents=True)
    (ws / "architecture" / "index.md").write_text("# Overview\nSystem.\n", encoding="utf-8")
    lineage = CriticLineage(ws, ContractRepository(ROOT))

    fail_payload = {
        "schema_version": "ReviewCriticResult/v1",
        "status": "COMPLETED",
        "verdict": "FAIL",
        "findings": [
            {
                "severity": "major",
                "error_code": "ERR-CRITIC-FAIL",
                "message": "Missing detail",
                "target_page": "architecture/index.md",
            }
        ],
    }

    for round_no in range(1, MAX_HEAL_ROUNDS + 1):
        res = lineage.accept("review:critic", "spec-critic-agent", fail_payload)
        assert res["status"] == "REWORK"
        assert res["attempt"] == round_no

    exhausted = lineage.accept("review:critic", "spec-critic-agent", fail_payload)
    assert exhausted["status"] == "EXHAUSTED"
    assert exhausted["reopen"] == []
    assert lineage.status()["state"] == "EXHAUSTED"

    with pytest.raises(PipelineError) as exc_after:
        lineage.accept("review:critic", "spec-critic-agent", fail_payload)
    assert exc_after.value.code == "ERR-STAGE-PRECONDITION-FAILED"

    reopened = lineage.grant_extra_round(actor="person")
    assert reopened == ["architecture/index.md"]
    assert lineage.extra_rounds_granted() == MAX_EXTRA_ROUNDS

    again = lineage.accept("review:critic", "spec-critic-agent", fail_payload)
    assert again["status"] == "EXHAUSTED"
    with pytest.raises(PipelineError) as exc_extra:
        lineage.grant_extra_round(actor="person")
    assert exc_extra.value.code == "ERR-CRITIC-REWORK-EXHAUSTED"


def test_lease_ttl_and_max_total_refused_at_limit_plus_one(tmp_path: Path) -> None:
    """AC2 / S12.1 #12: LEASE_TTL_S (600s) and LEASE_MAX_TOTAL_S (3600s) refuse at limit + 1."""
    now = [10_000.0]
    store = LeaseStore(tmp_path / "ws_lease", clock=lambda: now[0])
    mgr = LeaseManager(KeyProvider.get_run_key(), store=store, clock=lambda: now[0])

    # 1. TTL boundary without heartbeats
    t1 = mgr.mint_lease("run-l1", "job-ttl-ok", "system-architect-agent", "h1", ["architecture/a.md"])
    now[0] = 10_000.0 + LEASE_TTL_S
    mgr.verify_lease(t1, "system-architect-agent", "job-ttl-ok")

    now[0] = 20_000.0
    t2 = mgr.mint_lease("run-l1", "job-ttl-over", "system-architect-agent", "h2", ["architecture/b.md"])
    now[0] = 20_000.0 + LEASE_TTL_S + 1
    with pytest.raises(LeaseError) as exc_ttl:
        mgr.verify_lease(t2, "system-architect-agent", "job-ttl-over")
    assert exc_ttl.value.code == "ERR-LEASE-EXPIRED"

    # 2. LEASE_MAX_TOTAL_S hard cap even with regular heartbeats
    t0 = 30_000.0
    now[0] = t0
    t3 = mgr.mint_lease("run-l2", "job-total-cap", "system-architect-agent", "h3", ["architecture/c.md"])
    t3_hb = mgr.mint_lease("run-l2", "job-total-hb", "system-architect-agent", "h3b", ["architecture/c2.md"])
    for step_s in (400, 800, 1200, 1600, 2000, 2400, 2800, 3200):
        now[0] = t0 + step_s
        assert mgr.heartbeat(t3) <= t0 + LEASE_MAX_TOTAL_S
        assert mgr.heartbeat(t3_hb) <= t0 + LEASE_MAX_TOTAL_S

    now[0] = t0 + LEASE_MAX_TOTAL_S
    mgr.verify_lease(t3, "system-architect-agent", "job-total-cap")

    now[0] = t0 + LEASE_MAX_TOTAL_S + 1
    with pytest.raises(LeaseError) as exc_hb:
        mgr.heartbeat(t3_hb)
    assert exc_hb.value.code == "ERR-LEASE-EXPIRED"

    with pytest.raises(LeaseError) as exc_unconsumed:
        mgr.verify_lease(t3_hb, "system-architect-agent", "job-total-hb")
    assert exc_unconsumed.value.code == "ERR-LEASE-EXPIRED"

    t4_start = 50_000.0
    now[0] = t4_start
    t4 = mgr.mint_lease(
        "run-l2",
        "job-total-over",
        "system-architect-agent",
        "h4",
        ["architecture/d.md"],
        duration_seconds=LEASE_MAX_TOTAL_S + 60,
    )
    now[0] = t4_start + LEASE_MAX_TOTAL_S + 1
    with pytest.raises(LeaseError) as exc_total:
        mgr.verify_lease(t4, "system-architect-agent", "job-total-over")
    assert exc_total.value.code == "ERR-LEASE-EXPIRED"
