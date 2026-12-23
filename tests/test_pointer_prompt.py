"""P06-22: Pointer prompt <= max_subagent_prompt_chars (S05.4) and job-file context injection (S10.8)."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from pathlib import Path
from unittest import mock

import pytest

import architect_framework  # noqa: F401
from architect_framework.application import ports as app_ports
from architect_framework.application.catalog_pin import pin_catalog, pinned_digest
from architect_framework.application.fsm.run_fsm import RunFSM
from architect_framework.application.kernel.atomic_commit import extended
from architect_framework.application.kernel.context_broker import SkillContextBroker
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.kernel.lease_manager import LeaseManager
from architect_framework.application.orchestrator import UltraThinLeader
from architect_framework.application.stages.stage3_envelope import (
    MAX_SUBAGENT_PROMPT_CHARS,
    POINTER_PROMPT_INSTRUCTION,
    build_job_record,
    build_pointer_prompt,
    issue_job_lease,
    pointer_prompt_for_job,
    validate_pointer_prompt,
)
from architect_framework.application.stages.stage3_wave import Stage3WaveAuthoringService
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import LeaseError, SchemaError
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.skills import catalog_deriver
from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog
from architect_framework.interfaces.mcp.server import ArchitectMcpServer
from tests.e2e.test_stage1_audit_flow import ORDERS

ROOT = Path(__file__).resolve().parents[1]
FULL_PACKAGE_MIN = ROOT / "tests" / "fixtures" / "skill-roots" / "full_package_min"


@pytest.fixture(scope="module", autouse=True)
def _share_bundled_catalog_derivation() -> object:
    """Share immutable bundled and matching fixture catalog derivations across this module so tests run <60s (F5)."""
    bundled_root = (ROOT / "exported_skills").resolve()
    plugin_resolved = ROOT.resolve()
    orig_derive = catalog_deriver.derive
    cached: dict[tuple[object, ...], dict[str, object]] = {}

    def _root_sig(root) -> tuple[object, ...] | None:  # type: ignore[no-untyped-def]
        root_path = Path(root.path).resolve()
        if root.origin == "bundled" and root_path == bundled_root:
            return ("bundled", str(bundled_root))
        if root.origin != "bundled" and root_path.is_dir():
            files = tuple(
                (p.relative_to(root_path).as_posix(), p.stat().st_size, p.read_bytes())
                for p in sorted(root_path.rglob("*"))
                if p.is_file()
            )
            return (root.origin, str(root_path), files)
        return None

    def _cached_derive(roots, plugin_root, tree_path=None, page_classes_path=None):  # type: ignore[no-untyped-def]
        if Path(plugin_root).resolve() == plugin_resolved:
            sigs = tuple(_root_sig(r) for r in roots)
            if all(s is not None for s in sigs):
                key = (sigs, str(plugin_resolved), str(tree_path or ""), str(page_classes_path or ""))
                if key not in cached:
                    cached[key] = orig_derive(roots, plugin_root, tree_path=tree_path, page_classes_path=page_classes_path)
                return cached[key]
        return orig_derive(roots, plugin_root, tree_path=tree_path, page_classes_path=page_classes_path)

    with mock.patch.object(catalog_deriver, "derive", side_effect=_cached_derive):
        yield


@pytest.fixture(scope="module")
def shared_full_package_workspace(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path, str]:
    """Derive and pin FULL_PACKAGE_MIN once for S10.8 job-record tests (F5)."""
    base = tmp_path_factory.mktemp("s108_pkg")
    ws = _make_orders_workspace(base)
    skill_root = base / "user_skills"
    shutil.copytree(FULL_PACKAGE_MIN, skill_root)
    env_patch = {
        "AAF_SKILL_ROOTS": str(skill_root),
        "JEV_API_KEY": "",
        "AAF_DECISION_API_KEY": "",
        "SDD_JUDGE_API_KEY": "",
        "JEV_KEY": "",
    }
    with mock.patch.dict(os.environ, env_patch):
        repo = ContractRepository(ROOT)
        catalog = FrameCatalog(ws, ROOT)
        prev_ports = app_ports.bind_ports(contract_repo=repo, frame_catalog=catalog)
        try:
            digest = pin_catalog(ws, "run-s108-shared")
            assert digest
            return ws, skill_root, digest
        finally:
            app_ports._BOUND.clear()
            app_ports._BOUND.update(prev_ports)


def _make_orders_workspace(base: Path) -> Path:
    ws = base / "orders_ws"
    (ws / "docs").mkdir(parents=True)
    (ws / "docs" / "orders.md").write_text(ORDERS, encoding="utf-8")
    return ws


def test_prompt_at_520_cap_passes_and_521_raises_err_limit_exceeded() -> None:
    """AC1: Prompt at exactly 520 chars passes; 521 chars is refused with ERR-LIMIT-EXCEEDED."""
    base_lease = {"signature": "a" * 64}
    job_file = ".aaf/jobs/wave--w1--job-00.json"
    sample = build_pointer_prompt("wave--w1--job-00", base_lease, job_file)
    assert len(sample) <= MAX_SUBAGENT_PROMPT_CHARS
    assert "wave--w1--job-00" in sample
    assert "a" * 64 in sample
    assert job_file in sample
    assert POINTER_PROMPT_INSTRUCTION in sample
    assert MAX_SUBAGENT_PROMPT_CHARS == 520

    # Pad job_id so the rendered prompt is exactly MAX_SUBAGENT_PROMPT_CHARS (520)
    deficit = MAX_SUBAGENT_PROMPT_CHARS - len(sample)
    exact_job_id = "wave--w1--job-00-" + ("x" * (deficit - 1))
    at_cap = build_pointer_prompt(exact_job_id, base_lease, job_file)
    assert len(at_cap) == 520
    assert validate_pointer_prompt(at_cap) == at_cap

    # One char over (521) must fail closed with ERR-LIMIT-EXCEEDED
    over_job_id = exact_job_id + "y"
    with pytest.raises(SchemaError) as exc_build:
        build_pointer_prompt(over_job_id, base_lease, job_file)
    assert exc_build.value.code == "ERR-LIMIT-EXCEEDED"
    assert "521" in exc_build.value.message
    assert "520" in exc_build.value.message

    with pytest.raises(SchemaError) as exc_val:
        validate_pointer_prompt(at_cap + "!")
    assert exc_val.value.code == "ERR-LIMIT-EXCEEDED"


def test_no_source_text_in_prompt_and_everything_in_job_file(tmp_path: Path) -> None:
    """AC2: Prompt carries zero source text or full contract body; everything else lives in the job file."""
    ws = _make_orders_workspace(tmp_path)
    sentinel_source = "UNIQUE_SOURCE_INVARIANT_7741: Orders must reconcile with escrow ledger."
    (ws / "docs" / "orders.md").write_text(ORDERS + "\n" + sentinel_source + "\n", encoding="utf-8")

    # Stage 0 reviewer job (decision.review/prompt.md is 1976 chars on disk)
    server = ArchitectMcpServer(ws, contracts_dir=ROOT / "contracts", harness="dsh")
    started = server.architect_run_start(goal="Document orders with escrow invariant")
    action = started["action"]
    assert action["action"] == "DISPATCH"
    assert action["job_id"] == "decide:DP-01"

    prompt = action["subagent_prompt"]
    assert len(prompt) <= MAX_SUBAGENT_PROMPT_CHARS
    assert action["job_id"] in prompt
    assert action["lease"]["signature"] in prompt
    assert ".aaf/jobs/decide_DP-01.json" in prompt
    assert POINTER_PROMPT_INSTRUCTION in prompt
    assert sentinel_source not in prompt
    assert "Orders Service Specification" not in prompt
    assert "Act as the independent reviewer" not in prompt

    # Full prompt/instructions, input, schema, and context live in the job file
    job_record = json.loads((ws / ".aaf" / "jobs" / "decide_DP-01.json").read_text(encoding="utf-8"))
    assert "Act as the independent reviewer" in job_record["instructions"]
    assert job_record["output_schema"] == "contracts/schemas/jev_verdict_contract.schema.json"
    assert job_record["input"]["dp_id"] == "DP-01"
    assert "context" in job_record

    # Explicit source text injection check refuses prompts carrying source text
    with pytest.raises(SchemaError) as src_exc:
        validate_pointer_prompt(
            f"job_id: j1; {sentinel_source}",
            source_texts=[sentinel_source],
        )
    assert src_exc.value.code == "ERR-SCHEMA-VALIDATION-FAILED"


@pytest.mark.parametrize("harness", ["dsh", "claude"])
def test_dispatch_callers_obey_pointer_brief_and_cap(tmp_path: Path, harness: str) -> None:
    """AC1/AC2: RunService.job_envelope, UltraThinLeader._dispatch, and Stage3WaveAuthoringService.host_dispatch emit <=520 pointer briefs."""
    ws = _make_orders_workspace(tmp_path)
    server = ArchitectMcpServer(ws, contracts_dir=ROOT / "contracts", harness=harness)

    # 1. RunService.job_envelope with >520-char audit prompt (harvest.audit/prompt.md is 525 chars)
    audit_job = server.stage_execution.audit.job(run_id="run-ptr-1")
    assert len(audit_job["prompt"]) > MAX_SUBAGENT_PROMPT_CHARS
    audit_env = server.run_service.job_envelope(audit_job, {"input": audit_job["input"]})
    assert audit_env.subagent_prompt is not None
    assert len(audit_env.subagent_prompt) <= MAX_SUBAGENT_PROMPT_CHARS
    assert "audit:harvest" in audit_env.subagent_prompt
    assert audit_env.lease is not None
    assert audit_env.lease["signature"] in audit_env.subagent_prompt
    assert ".aaf/jobs/audit_harvest.json" in audit_env.subagent_prompt
    assert POINTER_PROMPT_INSTRUCTION in audit_env.subagent_prompt

    # 2. UltraThinLeader._dispatch for worker job (wave)
    fsm = RunFSM(ROOT / "contracts", ws)
    fsm.current_state = "STAGE2_AWAITING_TREE_APPROVAL"
    leader = UltraThinLeader(fsm, plan_approved=lambda: True, harness_id=harness)
    leader.lease_factory = server.run_service.lease_for_job
    worker_env = leader._dispatch("STAGE2_AWAITING_TREE_APPROVAL")
    assert worker_env.subagent_prompt is not None
    assert len(worker_env.subagent_prompt) <= MAX_SUBAGENT_PROMPT_CHARS
    assert worker_env.lease is not None
    assert worker_env.lease["signature"] in worker_env.subagent_prompt
    assert ".aaf/jobs/wave_batch_1.json" in worker_env.subagent_prompt
    assert POINTER_PROMPT_INSTRUCTION in worker_env.subagent_prompt
    host_call = (worker_env.details or {}).get("host_call") or {}
    if harness == "dsh":
        dispatched_prompt = host_call["args"]["args"]["batches"][0]["p"]
    else:
        dispatched_prompt = host_call["args"]["calls"][0]["prompt"]
    assert dispatched_prompt == worker_env.subagent_prompt
    wave_job_record = json.loads((ws / ".aaf" / "jobs" / "wave_batch_1.json").read_text(encoding="utf-8"))
    assert "Author source-grounded" in wave_job_record["instructions"]

    # 3. Stage3WaveAuthoringService.host_dispatch with long contract prompt and source text isolation
    service = Stage3WaveAuthoringService(
        ws,
        lease_mgr=LeaseManager(KeyProvider.get_run_key()),
        harness_id=harness,
    )
    service.resolve_template_identity = lambda *a, **kw: "output-template-overview.md"  # type: ignore[method-assign]
    node = {
        "path": "architecture/index.md",
        "owner_skill": "system-architect-agent",
        "page_class": "overview",
        "source": "skeleton",
    }
    wave_jobs = service.prepare_wave("run-ptr-1", "w1", [node])
    long_contract_prompt = (ROOT / "contracts" / "tasks" / "wave.author" / "prompt.md").read_text(encoding="utf-8")
    rendered = service.host_dispatch(wave_jobs, long_contract_prompt)
    if harness == "dsh":
        wave_prompt = rendered["args"]["args"]["batches"][0]["p"]
    else:
        wave_prompt = rendered["args"]["calls"][0]["prompt"]
    assert len(wave_prompt) <= MAX_SUBAGENT_PROMPT_CHARS
    assert wave_jobs[0].job_id in wave_prompt
    assert wave_jobs[0].lease_ticket.signature in wave_prompt
    assert f".aaf/jobs/{wave_jobs[0].job_id}/task_envelope.json" in wave_prompt
    assert POINTER_PROMPT_INSTRUCTION in wave_prompt
    assert "Author source-grounded" not in wave_prompt
    task_env = json.loads((ws / ".aaf" / "jobs" / wave_jobs[0].job_id / "task_envelope.json").read_text(encoding="utf-8"))
    assert task_env["instructions"] == long_contract_prompt


def test_job_file_context_injection_and_pinning_isolation(
    tmp_path: Path,
    shared_full_package_workspace: tuple[Path, Path, str],
) -> None:
    """S10.8: Job file carries context{leaf_key, root, always_load, references_index, never_load_as_authority, package_status}, omits missing without failing, excludes forbidden paths, and resists mid-run skill edits."""
    ws = _make_orders_workspace(tmp_path)
    _, skill_root, _ = shared_full_package_workspace
    leaf_dir = skill_root / "domains" / "03-application" / "backend-service-architect"

    env_patch = {
        "AAF_SKILL_ROOTS": str(skill_root),
        "JEV_API_KEY": "",
        "AAF_DECISION_API_KEY": "",
        "SDD_JUDGE_API_KEY": "",
        "JEV_KEY": "",
    }
    with mock.patch.dict(os.environ, env_patch):
        repo = ContractRepository(ROOT)
        catalog = FrameCatalog(ws, ROOT)
        prev_ports = app_ports.bind_ports(contract_repo=repo, frame_catalog=catalog)
        try:
            run_id = "run-s108-1"
            digest = pin_catalog(ws, run_id)
            assert digest and pinned_digest(ws, run_id) == digest

            lease_mgr = LeaseManager(KeyProvider.get_run_key())
            target = "architecture/02-domains/03-application/orders/backend-service-architect/00-overview/backend-service-architect-overview.md"
            ticket = lease_mgr.mint_lease(
                run_id,
                "wave--w1--job-00",
                "backend-service-architect",
                "charter",
                [target, ".aaf/jobs/wave--w1--job-00.json"],
            )
            job_spec = {
                "job_id": "wave--w1--job-00",
                "kind": "wave",
                "stage": "stage3",
                "target_agent": "backend-service-architect",
                "owner_skill": "backend-service-architect",
                "target_paths": [target],
                "write_scopes": [target, ".aaf/jobs/wave--w1--job-00.json"],
                "node": {
                    "path": target,
                    "owner_skill": "backend-service-architect",
                    "kind": "domain",
                },
                "prompt": "Author the backend service overview.",
            }
            record = build_job_record(
                ws,
                job=job_spec,
                run_id=run_id,
                attempt=1,
                lease=ticket.__dict__,
            )

            ctx = record["context"]
            assert ctx["leaf_key"] == "domain:03-application/backend-service-architect"
            assert ctx["package_status"] == "verified"
            assert ctx["root"].startswith(f".aaf/derived/{digest}/packages/")
            assert ctx["never_load_as_authority"] == ["future phase", "uncited sibling prose", "historical sample"]

            always_paths = [entry["path"] for entry in ctx["always_load"]]
            assert any(p.endswith("SKILL.md") for p in always_paths)
            assert any(p.endswith("references/prompt-contract.md") for p in always_paths)
            for entry in ctx["always_load"]:
                copied = extended(ws / entry["path"])
                assert copied.is_file()
                assert hashlib.sha256(copied.read_bytes()).hexdigest() == entry["sha256"]

            ref_names = [Path(r["path"]).name for r in ctx["references_index"]]
            assert "domain-rules.md" in ref_names
            assert "prompt-contract.md" not in ref_names
            for ref in ctx["references_index"]:
                assert ref["first_heading"]
                assert ref["bytes"] > 0
                assert extended(ws / ref["path"]).is_file()

            # Forbidden files never appear in always_load or references_index
            all_listed = always_paths + [r["path"] for r in ctx["references_index"]]
            for forbidden in ("evaluations", "agents", "scripts", "README.md", "package.yml"):
                assert all(forbidden not in Path(p).parts for p in all_listed)

            # issue_job_lease persists S10.8 context inside the written job file
            ws3 = tmp_path / "lease_ws"
            ws3.mkdir()
            (ws3 / "docs").mkdir()
            (ws3 / "docs" / "orders.md").write_text(ORDERS, encoding="utf-8")
            prev_ports3 = dict(app_ports._BOUND)
            try:
                server3 = ArchitectMcpServer(ws3, contracts_dir=ROOT / "contracts", harness="dsh")
                run_id3 = server3.fsm.ensure_run_id()
                pin_catalog(ws3, run_id3)
                target3 = "architecture/02-domains/03-application/orders/backend-service-architect/00-overview/backend-service-architect-overview.md"
                issue_job_lease(
                    server3.run_service,
                    {
                        "job_id": "wave--w1--job-00",
                        "kind": "wave",
                        "stage": "stage3",
                        "target_agent": "backend-service-architect",
                        "owner_skill": "backend-service-architect",
                        "target_paths": [target3],
                        "write_scopes": [target3, ".aaf/jobs/wave--w1--job-00.json"],
                        "prompt": "Author overview.",
                    },
                )
                persisted = json.loads((ws3 / ".aaf" / "jobs" / "wave--w1--job-00.json").read_text(encoding="utf-8"))
                assert persisted["context"]["leaf_key"] == "domain:03-application/backend-service-architect"
                assert persisted["context"]["package_status"] == "verified"
                assert persisted["instructions"] == "Author overview."
            finally:
                app_ports._BOUND.clear()
                app_ports._BOUND.update(prev_ports3)

            # Mid-run edit of SKILL.md in skill root must NOT change the pinned run's copied file
            skill_md = leaf_dir / "SKILL.md"
            original_skill_bytes = skill_md.read_bytes()
            original_copy = extended(ws / next(p for p in always_paths if p.endswith("SKILL.md")))
            original_bytes = original_copy.read_bytes()
            try:
                skill_md.write_text("# Tampered mid-run\nEvil instruction\n", encoding="utf-8")
                os.utime(skill_md, (skill_md.stat().st_atime + 120, skill_md.stat().st_mtime + 120))

                ctx_reloaded = SkillContextBroker().resolve_leaf_context(
                    node=job_spec["node"],
                    workspace_root=ws,
                    frame_catalog=catalog,
                    run_id=run_id,
                )
                assert original_copy.read_bytes() == original_bytes
                reloaded_skill = next(e for e in ctx_reloaded["always_load"] if e["path"].endswith("SKILL.md"))
                assert reloaded_skill["sha256"] == hashlib.sha256(original_bytes).hexdigest()
                # package_status reflects modified package.yml without rejecting
                assert ctx_reloaded["package_status"] == "modified"
            finally:
                skill_md.write_bytes(original_skill_bytes)
        finally:
            app_ports._BOUND.clear()
            app_ports._BOUND.update(prev_ports)

    # Bundled descriptor-only leaf (no SKILL.md) puts missing entries in missing_context[] and never fails
    ws2 = tmp_path / "bundled_ws"
    ws2.mkdir()
    with mock.patch.dict(os.environ, {**env_patch, "AAF_SKILL_ROOTS": ""}):
        bundled_catalog = FrameCatalog(ws2, ROOT)
        prev_ports = app_ports.bind_ports(contract_repo=ContractRepository(ROOT), frame_catalog=bundled_catalog)
        try:
            bundled_ctx = SkillContextBroker().resolve_leaf_context(
                node={
                    "path": "architecture/02-domains/01-business/business-architect/00-overview.md",
                    "owner_skill": "business-architect",
                    "kind": "domain",
                },
                workspace_root=ws2,
                frame_catalog=bundled_catalog,
            )
            assert bundled_ctx["package_status"] == "absent"
            assert "SKILL.md" in bundled_ctx["missing_context"]
        finally:
            app_ports._BOUND.clear()
            app_ports._BOUND.update(prev_ports)


def test_pointer_prompt_fails_closed_on_missing_fields_or_lease(tmp_path: Path) -> None:
    """F2 / T10: build_pointer_prompt, pointer_prompt_for_job, and leased UltraThinLeader fail closed on empty fields or missing lease."""
    valid_lease = {"signature": "b" * 64}
    layout = layout_for(tmp_path)

    for bad_lease in (None, "", {}, {"token_id": ""}):
        with pytest.raises(LeaseError) as lease_exc:
            build_pointer_prompt("wave:batch_1", bad_lease, ".aaf/jobs/wave_batch_1.json")
        assert lease_exc.value.code == "ERR-LEASE-REQUIRED"

        with pytest.raises(LeaseError) as job_lease_exc:
            pointer_prompt_for_job(layout, "wave:batch_1", bad_lease)
        assert job_lease_exc.value.code == "ERR-LEASE-REQUIRED"

    for bad_job_id in ("", "   "):
        with pytest.raises(SchemaError) as id_exc:
            build_pointer_prompt(bad_job_id, valid_lease, ".aaf/jobs/wave_batch_1.json")
        assert id_exc.value.code == "ERR-SCHEMA-VALIDATION-FAILED"

        with pytest.raises(SchemaError) as ptr_id_exc:
            pointer_prompt_for_job(layout, bad_job_id, valid_lease)
        assert ptr_id_exc.value.code == "ERR-SCHEMA-VALIDATION-FAILED"

    for bad_path in ("", "   ", Path("")):
        with pytest.raises(SchemaError) as path_exc:
            build_pointer_prompt("wave:batch_1", valid_lease, bad_path)
        assert path_exc.value.code == "ERR-SCHEMA-VALIDATION-FAILED"

    # Unleased UltraThinLeader keeps validated relay prompt (never "lease_token: none" or absent job_file pointer)
    fsm = RunFSM(ROOT / "contracts", tmp_path)
    fsm.current_state = "STAGE2_AWAITING_TREE_APPROVAL"
    unleased = UltraThinLeader(fsm, plan_approved=lambda: True, harness_id="dsh")
    relay_env = unleased._dispatch("STAGE2_AWAITING_TREE_APPROVAL")
    assert relay_env.lease is None
    assert relay_env.subagent_prompt is not None
    assert "lease_token: none" not in relay_env.subagent_prompt
    assert ".aaf/jobs/wave_batch_1.json" not in relay_env.subagent_prompt

    # Leased UltraThinLeader whose lease_factory omits a token must fail closed with ERR-LEASE-REQUIRED
    broken_leader = UltraThinLeader(fsm, plan_approved=lambda: True, harness_id="dsh")
    broken_leader.lease_factory = lambda _job: {}
    with pytest.raises(LeaseError) as leader_exc:
        broken_leader._dispatch("STAGE2_AWAITING_TREE_APPROVAL")
    assert leader_exc.value.code == "ERR-LEASE-REQUIRED"


def test_target_agent_only_build_job_record_resolves_context(
    shared_full_package_workspace: tuple[Path, Path, str],
) -> None:
    """F3: build_job_record with only target_agent or agent_id (no owner_skill or node) resolves S10.8 package context."""
    ws, _, digest = shared_full_package_workspace
    target = "architecture/02-domains/03-application/orders/backend-service-architect/00-overview/backend-service-architect-overview.md"
    lease_mgr = LeaseManager(KeyProvider.get_run_key())
    prev_ports = app_ports.bind_ports(contract_repo=ContractRepository(ROOT), frame_catalog=FrameCatalog(ws, ROOT))
    try:
        for key in ("target_agent", "agent_id"):
            ticket = lease_mgr.mint_lease(
                "run-s108-shared",
                f"wave--w1--{key}",
                "backend-service-architect",
                "charter",
                [target, f".aaf/jobs/wave--w1--{key}.json"],
            )
            record = build_job_record(
                ws,
                job={
                    "job_id": f"wave--w1--{key}",
                    "kind": "wave",
                    "stage": "stage3",
                    key: "backend-service-architect",
                    "target_paths": [target],
                    "write_scopes": [target, f".aaf/jobs/wave--w1--{key}.json"],
                    "subagent_prompt": "Author the service overview from sources.",
                },
                run_id="run-s108-shared",
                attempt=1,
                lease=ticket.__dict__,
            )
            ctx = record["context"]
            assert record["owner_skill"] == "backend-service-architect"
            assert record["instructions"] == "Author the service overview from sources."
            assert ctx["leaf_key"] == "domain:03-application/backend-service-architect"
            assert ctx["package_status"] == "verified"
            assert ctx["root"].startswith(f".aaf/derived/{digest}/packages/")
            assert any(e["path"].endswith("SKILL.md") for e in ctx["always_load"])
            assert any(r["path"].endswith("domain-rules.md") for r in ctx["references_index"])
    finally:
        app_ports._BOUND.clear()
        app_ports._BOUND.update(prev_ports)


def test_validate_pointer_prompt_multiline_and_structural_prefixes() -> None:
    """F4: validate_pointer_prompt rejects 6-11 char source snippets in both single-line and multi-line inputs without prefix false positives."""
    prompt = build_pointer_prompt("wave:batch_1", {"signature": "c" * 64}, ".aaf/jobs/wave_batch_1.json")

    for secret in ("API_KEY=99", "# Header\nAPI_KEY=99\nfooter\n", "ok\n123456\n"):
        with pytest.raises(SchemaError) as exc:
            validate_pointer_prompt(f"{prompt} API_KEY=99 123456", source_texts=[secret])
        assert exc.value.code == "ERR-SCHEMA-VALIDATION-FAILED"

    # Brief structural prefixes from pointer template do not false-positive when passed as source text
    assert validate_pointer_prompt(prompt, source_texts=["job_id:\nlease_token:\njob_file:\n"]) == prompt


def test_stage3_wave_get_derived_reuses_pinned_digest(tmp_path: Path) -> None:
    """F6: Stage3WaveAuthoringService._get_derived passes pinned catalog_digest when run is pinned."""
    ws = _make_orders_workspace(tmp_path)
    server = ArchitectMcpServer(ws, contracts_dir=ROOT / "contracts", harness="dsh")
    run_id = server.fsm.ensure_run_id()
    digest = pin_catalog(ws, run_id)
    assert digest

    mock_catalog = mock.MagicMock()
    mock_catalog.derived.return_value = {"catalog_digest": digest, "skeleton": {}, "catalog": {}}
    service = Stage3WaveAuthoringService(ws, frame_catalog=mock_catalog)
    derived = service._get_derived(run_id)
    assert derived["catalog_digest"] == digest
    mock_catalog.derived.assert_called_once_with(run={"catalog_digest": digest})

