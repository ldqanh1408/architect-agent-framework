"""Test support: drive real Stage 0..3 services to produce signed gate evidence."""

from __future__ import annotations

from pathlib import Path

from architect_framework.application.kernel.context_broker import SkillContextBroker
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.kernel.lease_manager import LeaseManager
from architect_framework.application.stages.stage0_probe import Stage0ProbeService
from architect_framework.application.stages.stage1_harvest import Stage1HarvestService
from architect_framework.application.stages.stage2_tree import Stage2TreePlannerService
from architect_framework.application.stages.stage3_wave import MAX_PAGES_PER_BATCH, Stage3WaveAuthoringService
from architect_framework.application.stages.stage4_lineage import CriticLineage
from architect_framework.infrastructure.security.secret_scanner import SecretScanner
from tests.interaction_support import record_approval


def materialize_valid_pipeline_evidence(
    workspace: Path,
    *,
    contracts_repo,
    jev_gateway,
    frame_catalog,
    asset_resolver,
    run_id: str = "run-e2e",
    contexts: list[str] | None = None,
) -> list[Path]:
    """Run actual probes, harvest, approval, leases and page validation/commit.

    No completion artifacts are handwritten or mocked: the same services used by
    production create and sign each evidence item.
    """
    # This is explicit source input for the test pipeline, not a generated gate
    # artifact. Stage 0 must scan it before any architecture evidence is written.
    source_brief = workspace / "requirements" / "core-system-brief.md"
    source_brief.parent.mkdir(parents=True, exist_ok=True)
    if not source_brief.exists():
        source_brief.write_text(
            "# Core System Source Brief\n\n"
            "The core service SHALL authenticate every inbound request using a verified identity.\n\n"
            "## Persistence Requirements\n\n"
            "The service MUST preserve authoritative records and reject writes that violate ownership.\n\n"
            "## API Requirements\n\n"
            "The service SHALL expose versioned interfaces and validate every request payload.\n",
            encoding="utf-8",
        )

    KeyProvider.get_run_key()
    scanner = SecretScanner()
    probe = Stage0ProbeService(
        workspace,
        contracts_repo=contracts_repo,
        jev_gateway=jev_gateway,
        scanner=scanner,
        frame_catalog=frame_catalog,
    )
    probe_result = probe.execute_probe(goal="Test a verified architecture pipeline", assume_defaults=True)
    assert probe_result["status"] == "PROBED"

    context_names = contexts or ["core"]
    harvest = Stage1HarvestService(workspace, contracts_repo=contracts_repo, jev_gateway=jev_gateway)
    harvest_result = harvest.execute_harvest(candidate_contexts=context_names, run_id=run_id)
    assert harvest_result["status"] == "HARVESTED"
    import json
    canonical_ledger = json.loads((workspace / ".aaf" / "canonical-architecture-ledger.json").read_text(encoding="utf-8"))
    source_clause_lines = [
        f"Source clause {clause['clause_id']}: {clause['summary']}"
        for clause in canonical_ledger.get("clauses", [])
    ]
    assert source_clause_lines, "E2E fixture must contain traceable source clauses"

    planner = Stage2TreePlannerService(
        workspace,
        contracts_repo=contracts_repo,
        frame_catalog=frame_catalog,
        jev_gateway=jev_gateway,
    )
    preview = planner.plan_tree(run_id=run_id, candidate_contexts=context_names, profile="minimal")
    preview_dict = preview.to_dict()
    approval = planner.handle_approval_action(
        "approve", approval_answer=record_approval(workspace, preview_dict, run_id=run_id)
    )
    assert approval["status"] == "APPROVED"

    author = Stage3WaveAuthoringService(
        workspace,
        lease_mgr=LeaseManager(KeyProvider.get_run_key()),
        contracts_repo=contracts_repo,
        context_broker=SkillContextBroker(scanner=scanner),
        asset_resolver=asset_resolver,
        frame_catalog=frame_catalog,
    )
    node_payloads = [node.to_dict() for node in preview.nodes]
    jobs = [
        job
        for wave_idx, start in enumerate(range(0, len(node_payloads), MAX_PAGES_PER_BATCH))
        for job in author.prepare_wave(
            run_id=run_id,
            wave_id=f"W{wave_idx}",
            nodes=node_payloads[start : start + MAX_PAGES_PER_BATCH],
        )
    ]
    _topic_words = (
        "ingress", "quorum", "ledger", "snapshot", "dispatch", "throttle", "circuit", "replica",
        "topology", "partition", "codec", "backoff", "gateway", "horizon", "conduit", "lattice",
        "sentinel", "relay", "broker", "archive", "vector", "stream", "beacon", "signal",
    )
    written: list[Path] = []
    for job_idx, job in enumerate(jobs):
        rel = job.target_path
        topic_a = _topic_words[job_idx % len(_topic_words)]
        topic_b = _topic_words[(job_idx * 5 + 3) % len(_topic_words)]
        page_tag = f"facet{chr(97 + job_idx // 26)}{chr(97 + job_idx % 26)}"
        content_lines = [
            f"# {Path(rel).stem.replace('-', ' ').title()}",
            "",
            f"Document path: {rel}",
            f"Assigned owner: {job.agent_id}",
            f"Page class: {job.page_class}",
            f"This {page_tag} specification governs {topic_a} coordination and {topic_b} boundaries.",
            "",
        ]
        resolver = asset_resolver if asset_resolver is not None else author.asset_resolver
        slot_spec = {"page_class": job.page_class}
        if job.template_identity:
            slot_spec["template"] = job.template_identity
        headings = resolver.headings_for_slot(slot_spec)
        for h_idx, heading in enumerate(headings):
            w1 = _topic_words[(job_idx * 3 + h_idx) % len(_topic_words)]
            w2 = _topic_words[(job_idx * 7 + h_idx * 2 + 1) % len(_topic_words)]
            content_lines.extend([
                f"## {heading}",
                f"The {page_tag} {w1} component enforces {heading} contracts across {w2} boundaries.",
                f"Traceability for {job.page_class} binds {rel} to {w1} owner {job.agent_id} under {page_tag}.",
            ])
        for index in range(1, 11):
            w1 = _topic_words[(job_idx * 5 + index) % len(_topic_words)]
            w2 = _topic_words[(job_idx * 11 + index * 3) % len(_topic_words)]
            sec_tag = f"{page_tag}sec{chr(97 + index)}"
            content_lines.extend([
                f"## {index}. Section {index}",
                f"Section {sec_tag} isolates {w1} state transitions from {w2} failure propagation.",
                f"Operational {sec_tag} invariants constrain {job.page_class} writes within {rel} for {job.agent_id}.",
            ])
        content_lines.extend([
            "",
            "## Source evidence anchors",
            *source_clause_lines,
        ])
        content_lines.extend([
            "",
            "```mermaid",
            "flowchart TD",
            "  Source[Verified source evidence] --> Design[Architecture decision]",
            "  Design --> Review[Independent review]",
            "```",
            "",
        ])
        written.append(author.commit_job_output(job, "\n".join(content_lines)))
    return written

from typing import Any


def pass_critic(workspace: Path | str, contracts_repo: Any = None) -> dict[str, Any]:
    """Record a passing critic attempt through the real lineage path, for tests that build evidence without a host."""
    critic = CriticLineage(workspace, contracts_repo)
    payload = {"schema_version": "ReviewCriticResult/v1", "status": "COMPLETED", "target_page": "architecture/", "verdict": "PASS", "findings": []}
    return critic.accept(critic.plan.job_id("review"), "test-critic", payload)
