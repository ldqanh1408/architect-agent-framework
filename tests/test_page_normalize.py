"""Tests for P08-23: leading reasoning block removal (E-13) and relative link depth repair (E-14)."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from architect_framework.application import ports as app_ports
from architect_framework.application.documents.revisions import RevisionStore
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.read_models.run_report import (
    RUN_REPORT_REL,
    collect_run_report_records,
    render_run_report,
)
from architect_framework.application.run_key_store import RunKeyStore
from architect_framework.application.stages.stage3_page_normalize import (
    auto_repair_relative_links,
    strip_leading_think_block,
    strip_thinking_blocks,
)
from architect_framework.application.stages.stage4_verify import Stage4VerificationService
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import PipelineError, SecurityError
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway
from architect_framework.infrastructure.skills.asset_resolver import AssetResolver
from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog
from architect_framework.interfaces.mcp.server import ArchitectMcpServer
from tests.e2e_support import materialize_valid_pipeline_evidence, pass_critic

REPO_ROOT = Path(__file__).resolve().parents[1]
SYNTHETIC_KEY = "api_key='" + ("ab12cd34" * 5) + "'"
BLANK_JEV_ENV = {
    "JEV_API_KEY": "",
    "SDD_JUDGE_API_KEY": "",
    "JEV_KEY": "",
    "AAF_DECISION_API_KEY": "",
    "AAF_DECISION_RAIL": "",
}


def _write_file(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _write_tree_preview(ws: Path, paths: list[str]) -> None:
    layout = layout_for(ws)
    preview = {
        "schema_version": "aaf-tree-preview/v1",
        "digest": "preview-digest-001",
        "nodes": [{"path": p, "page_class": "overview", "owner_skill": "system-architect-agent"} for p in paths],
    }
    _write_file(layout.path("tree_preview"), json.dumps(preview, indent=2))


def _setup_wave_job(
    ws: Path,
    *,
    job_id: str = "wave:batch_1",
    targets: tuple[str, ...] = ("architecture/02-domains/02_billing/invoice-model.md",),
) -> tuple[ArchitectMcpServer, dict[str, object]]:
    _write_file(ws / "docs" / "spec.md", "# Spec\n\nSystem context.\n")
    server = ArchitectMcpServer(ws, contracts_dir=REPO_ROOT / "contracts")
    safe = job_id.replace(":", "_")
    lease = server.run_service.lease_for_job(
        {
            "job_id": job_id,
            "kind": "wave",
            "stage": "stage3",
            "target_agent": "system-architect-agent",
            "target_paths": list(targets),
            "write_scopes": [*targets, f".aaf/jobs/{safe}.json"],
            "input": {"pages": list(targets)},
        }
    )
    return server, lease


def _valid_diagram_page(body_extra: str = "") -> str:
    return (
        "---\n"
        "page_class: diagram\n"
        "---\n"
        "# Orders\n\n"
        "## Summary {#summary}\n\n"
        "Order domain diagram overview.\n\n"
        "## Context & Scope {#context}\n\n"
        "Order to invoice flow details.\n\n"
        "## View Decisions & Diagram Invariants {#decisions}\n\n"
        "Every order references a valid customer.\n\n"
        "## 3. Executable Boilerplate\n\n"
        "```mermaid\n"
        "flowchart TD\n"
        "  A[Order] --> B[Invoice]\n"
        "```\n\n"
        "## Diagram Source, Interfaces & Handoffs {#interfaces}\n\n"
        "Orders team owns order lifecycle.\n\n"
        "## Risks, Visual Ambiguities & Open Unknowns {#risks}\n\n"
        "None.\n\n"
        "## Verification & Traceability {#verification}\n\n"
        "Verified by deterministic checks.\n"
        f"{body_extra}"
    )


class PageNormalizeUnitTests(unittest.TestCase):
    def setUp(self) -> None:
        KeyProvider.reset()
        self.addCleanup(KeyProvider.reset)
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-norm-unit-")
        self.addCleanup(self._tmp.cleanup)
        self.ws = Path(self._tmp.name).resolve()

    def test_e13_v4_probe3_leading_and_inline_think(self) -> None:
        leading = "<think>plan…</think>\n---\nkind: domain\n---\n# Orders\n"
        cleaned, removed = strip_leading_think_block(leading)
        self.assertTrue(removed)
        self.assertTrue(cleaned.startswith("---\n"))
        self.assertEqual(cleaned, "---\nkind: domain\n---\n# Orders\n")
        self.assertEqual(strip_thinking_blocks(leading), cleaned)

        # Inline <think> in body must remain byte-identical (even if followed by '---' within 400 chars).
        inline_fm = "---\nkind: domain\n---\n# Orders\n\nBody <think>keep</think> text.\n"
        out_fm, rem_fm = strip_leading_think_block(inline_fm)
        self.assertFalse(rem_fm)
        self.assertEqual(out_fm, inline_fm)

        inline_hr = "# Orders\n\nBody <think>keep</think> text.\n---\nDivider.\n"
        out_hr, rem_hr = strip_leading_think_block(inline_hr)
        self.assertFalse(rem_hr)
        self.assertEqual(out_hr, inline_hr)

        # Leading block stripped while inline body <think> stays untouched.
        both = "  \n<THINK>\nreasoning\n</THINK>\n\n---\nkind: domain\n---\n# Orders\n\nKeep <think>keep</think> here.\n"
        out_both, rem_both = strip_leading_think_block(both)
        self.assertTrue(rem_both)
        self.assertEqual(out_both, "---\nkind: domain\n---\n# Orders\n\nKeep <think>keep</think> here.\n")

        # Unclosed <think> is not a complete leading block.
        unclosed = "<think>unclosed\n---\nkind: domain\n---\n# Orders\n"
        out_unclosed, rem_unclosed = strip_leading_think_block(unclosed)
        self.assertFalse(rem_unclosed)
        self.assertEqual(out_unclosed, unclosed)

    def test_e14_v4_probe3_cases(self) -> None:
        rel_page = "architecture/02-domains/02_billing/invoice-model.md"
        context_rel = "architecture/01-global-strategy/context.md"
        order_rel = "architecture/02-domains/01_orders/order-model.md"
        _write_file(self.ws / context_rel, "# Context\n")
        planned = {context_rel, order_rel, rel_page}

        body = (
            "# Invoice Model\n\n"
            "- [Context](../../../01-global-strategy/context.md)\n"
            "- [Order](order-model.md)\n"
            "- [Order Section](order-model.md#lifecycle)\n"
            "- [Valid Already](../01_orders/order-model.md)\n"
            "- [Missing](nope/missing.md)\n"
            "- [External](https://example.com/spec)\n"
            "- [Anchor](#details)\n"
        )
        fixed, rewrites = auto_repair_relative_links(body, rel_page, self.ws, planned)
        self.assertIn("- [Context](../../01-global-strategy/context.md)\n", fixed)
        self.assertIn("- [Order](../01_orders/order-model.md)\n", fixed)
        self.assertIn("- [Order Section](../01_orders/order-model.md#lifecycle)\n", fixed)
        self.assertIn("- [Valid Already](../01_orders/order-model.md)\n", fixed)
        self.assertIn("- [Missing](nope/missing.md)\n", fixed)
        self.assertIn("- [External](https://example.com/spec)\n", fixed)
        self.assertIn("- [Anchor](#details)\n", fixed)
        self.assertEqual(
            rewrites,
            [
                {"page": rel_page, "from": "../../../01-global-strategy/context.md", "to": "../../01-global-strategy/context.md"},
                {"page": rel_page, "from": "order-model.md", "to": "../01_orders/order-model.md"},
                {"page": rel_page, "from": "order-model.md#lifecycle", "to": "../01_orders/order-model.md#lifecycle"},
            ],
        )

    def test_e14_ambiguous_missing_and_band_peer_unchanged_and_dtg_reports(self) -> None:
        rel_guide = "architecture/03-cross-cutting/guide.md"
        ov1 = "architecture/02-domains/01_orders/overview.md"
        ov2 = "architecture/02-domains/02_billing/overview.md"
        peer = "architecture/02-domains/_shared-contracts/order-events/contract.md"
        planned = {rel_guide, ov1, ov2, peer}

        for p in (ov1, ov2, peer):
            _write_file(self.ws / p, "# Page\n\n" + "\n".join(f"## {i}. S{i}\nText." for i in range(1, 11)) + "\n")

        # Ambiguous filename (2 overview.md), 0 matches (nope/missing.md), and band-peer token overlap (orders-api/spec.md).
        guide_text = (
            "# Guide\n\n"
            + "\n".join(f"## {i}. Section {i}\nBody." for i in range(1, 11))
            + "\n- [Ambiguous](overview.md)\n"
            + "- [Missing](nope/missing.md)\n"
            + "- [BandPeer](../02-domains/_shared-contracts/orders-api/spec.md)\n"
        )
        fixed, rewrites = auto_repair_relative_links(guide_text, rel_guide, self.ws, planned)
        self.assertEqual(rewrites, [])
        self.assertEqual(fixed, guide_text)

        # Write guide and run Stage 4 DTG-03 broken link check.
        _write_file(self.ws / rel_guide, fixed)
        svc = Stage4VerificationService(
            self.ws, contracts_repo=ContractRepository(REPO_ROOT), gateway=UnifiedJevGateway(rail_a=False)
        )
        dag = svc.verify_dag()
        self.assertFalse(dag.checks["DTG-03_no_broken_links"]["passed"])
        self.assertEqual(dag.checks["DTG-03_no_broken_links"]["count"], 3)
        self.assertIn(f"{rel_guide} -> overview.md", dag.broken_links)
        self.assertIn(f"{rel_guide} -> nope/missing.md", dag.broken_links)
        self.assertIn(f"{rel_guide} -> ../02-domains/_shared-contracts/orders-api/spec.md", dag.broken_links)

    def test_e14_ignores_symlink_and_workspace_escape(self) -> None:
        if os.name == "nt":
            # Symlink creation may require privilege on Windows; test escape and non-file directory case directly.
            rel_page = "architecture/02-domains/02_billing/invoice-model.md"
            (self.ws / "architecture" / "01-global-strategy").mkdir(parents=True, exist_ok=True)
            _write_file(self.ws.parent / "outside.md", "# Outside\n")
            text = "# Invoice\n\n- [Esc](../../../../outside.md)\n- [Dir](../../../01-global-strategy)\n"
            fixed, rewrites = auto_repair_relative_links(text, rel_page, self.ws, {rel_page})
            self.assertEqual(rewrites, [])
            self.assertEqual(fixed, text)
            return

        rel_page = "architecture/02-domains/02_billing/invoice-model.md"
        outside = self.ws.parent / "outside.md"
        _write_file(outside, "# Outside\n")
        sym = self.ws / "architecture" / "01-global-strategy" / "context.md"
        sym.parent.mkdir(parents=True, exist_ok=True)
        sym.symlink_to(outside)
        text = "# Invoice\n\n- [Sym](../../../01-global-strategy/context.md)\n- [Esc](../../../../outside.md)\n"
        fixed, rewrites = auto_repair_relative_links(text, rel_page, self.ws, {rel_page})
        self.assertEqual(rewrites, [])
        self.assertEqual(fixed, text)


class JobCompleteAndRunReportNormalizeTests(unittest.TestCase):
    def setUp(self) -> None:
        KeyProvider.reset()
        self.addCleanup(KeyProvider.reset)
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-norm-job-")
        self.addCleanup(self._tmp.cleanup)
        self.ws = Path(self._tmp.name).resolve()

    def test_job_complete_strips_leading_think_before_validation_and_keeps_inline(self) -> None:
        target = "architecture/02-domains/01_orders/order-model.md"
        server, lease = _setup_wave_job(self.ws, targets=(target,))
        content = "<think>plan…</think>\n" + _valid_diagram_page("\nInline <think>keep</think> note.\n")

        res = server.architect_job_complete(
            job_id="wave:batch_1",
            agent_id="system-architect-agent",
            pages={target: content},
            lease_token=lease,
            idempotency_key="think-ok",
        )
        self.assertEqual(res["status"], "ACCEPTED")
        self.assertTrue(res.get("reasoning_block_removed"))
        written = (self.ws / target).read_text(encoding="utf-8")
        self.assertTrue(written.startswith("---\n"))
        self.assertIn("Inline <think>keep</think> note.", written)

        # Inline-only <think> leaves file byte-identical and does not flag reasoning_block_removed.
        target2 = "architecture/02-domains/02_billing/invoice-model.md"
        server2, lease2 = _setup_wave_job(self.ws / "inline_ws", targets=(target2,))
        inline_only = _valid_diagram_page("\nInline <think>keep</think> body.\n")
        res2 = server2.architect_job_complete(
            job_id="wave:batch_1",
            agent_id="system-architect-agent",
            pages={target2: inline_only},
            lease_token=lease2,
        )
        self.assertEqual(res2["status"], "ACCEPTED")
        self.assertFalse(res2.get("reasoning_block_removed"))
        self.assertEqual((self.ws / "inline_ws" / target2).read_text(encoding="utf-8"), inline_only)

    def test_job_complete_validation_still_rejects_secrets_in_think_and_bad_forms(self) -> None:
        target = "architecture/02-domains/01_orders/order-model.md"
        server, lease = _setup_wave_job(self.ws, targets=(target,))
        secret_in_think = f"<think>leaked {SYNTHETIC_KEY}</think>\n" + _valid_diagram_page()
        with self.assertRaises(SecurityError) as sec_ctx:
            server.architect_job_complete(
                job_id="wave:batch_1",
                agent_id="system-architect-agent",
                pages={target: secret_in_think},
                lease_token=lease,
            )
        self.assertEqual(sec_ctx.exception.code, "ERR-SECRET-IN-ARTIFACT")
        self.assertFalse((self.ws / target).exists())

        bad_form = "<think>plan</think>\n---\npage_class: diagram\n---\n# Bad\n\n## 3. Executable Boilerplate\n\nNo fence.\n"
        with self.assertRaises(PipelineError) as form_ctx:
            server.architect_job_complete(
                job_id="wave:batch_1",
                agent_id="system-architect-agent",
                pages={target: bad_form},
                lease_token=lease,
            )
        self.assertEqual(form_ctx.exception.code, "ERR-JOB-RESULT-REJECTED")
        self.assertIn("missing_code_fence", str(form_ctx.exception))
        self.assertEqual(form_ctx.exception.details["problems"][0]["rule"], "missing_code_fence")
        self.assertEqual(form_ctx.exception.details.get("refusal_count"), 1)
        self.assertFalse((self.ws / target).exists())

    def test_job_complete_repairs_links_and_run_report_count_matches(self) -> None:
        context_rel = "architecture/01-global-strategy/context.md"
        order_rel = "architecture/02-domains/01_orders/order-model.md"
        invoice_rel = "architecture/02-domains/02_billing/invoice-model.md"
        _write_file(self.ws / context_rel, "# Context\n")
        _write_tree_preview(self.ws, [context_rel, order_rel, invoice_rel])
        server, lease = _setup_wave_job(self.ws, targets=(invoice_rel,))
        run_id = lease["run_id"]

        # Unresolvable missing target stays unrepaired and is refused by E-15 links_and_ids without consuming lease.
        body_with_missing = (
            "<think>plan…</think>\n"
            "# Invoice Model\n\n"
            "- [Context](../../../01-global-strategy/context.md)\n"
            "- [Order](order-model.md)\n"
            "- [Missing](nope/missing.md)\n"
            "- [External](https://example.com)\n"
        )
        with self.assertRaises(PipelineError) as broken_ctx:
            server.architect_job_complete(
                job_id="wave:batch_1",
                agent_id="system-architect-agent",
                pages={invoice_rel: body_with_missing},
                lease_token=lease,
            )
        self.assertEqual(broken_ctx.exception.code, "ERR-JOB-RESULT-REJECTED")
        problems = broken_ctx.exception.details["problems"]
        self.assertEqual(len(problems), 1)
        self.assertEqual(problems[0]["rule"], "broken_link")
        self.assertIn("nope/missing.md", problems[0]["message"])
        self.assertEqual(broken_ctx.exception.details.get("refusal_count"), 1)
        self.assertFalse((self.ws / invoice_rel).exists())

        # Resubmitting without the unresolvable target repairs the 2 resolvable mis-pathed links and commits cleanly.
        body = (
            "<think>plan…</think>\n"
            "# Invoice Model\n\n"
            "- [Context](../../../01-global-strategy/context.md)\n"
            "- [Order](order-model.md)\n"
            "- [External](https://example.com)\n"
        )
        res = server.architect_job_complete(
            job_id="wave:batch_1",
            agent_id="system-architect-agent",
            pages={invoice_rel: body},
            lease_token=lease,
            idempotency_key="repair-key-1",
        )
        self.assertEqual(res["status"], "ACCEPTED")
        self.assertTrue(res.get("reasoning_block_removed"))
        self.assertEqual(
            res.get("links_repaired"),
            [
                {"page": invoice_rel, "from": "../../../01-global-strategy/context.md", "to": "../../01-global-strategy/context.md"},
                {"page": invoice_rel, "from": "order-model.md", "to": "../01_orders/order-model.md"},
            ],
        )
        committed = (self.ws / invoice_rel).read_text(encoding="utf-8")
        self.assertTrue(committed.startswith("# Invoice Model\n"))
        self.assertIn("(../../01-global-strategy/context.md)", committed)
        self.assertIn("(../01_orders/order-model.md)", committed)
        self.assertIn("(https://example.com)", committed)

        # Idempotent replay returns identical response and does not double-count.
        replay = server.architect_job_complete(
            job_id="wave:batch_1",
            agent_id="system-architect-agent",
            pages={invoice_rel: body},
            lease_token=lease,
            idempotency_key="repair-key-1",
        )
        self.assertEqual(replay, res)

        records = collect_run_report_records(self.ws, receipt={"run_id": run_id}, verified=False)
        self.assertEqual(records["checks"]["links_repaired"], len(res["links_repaired"]))
        report = render_run_report(records)
        self.assertIn("| Links repaired | 2 |", report)

        # Prior unrelated run's revision must not leak into current run's count.
        other_store = RevisionStore(layout_for(self.ws), "run-other")
        other_store.record_worker_commit(
            order_rel,
            "# Order\n",
            agent_id="system-architect-agent",
            job_id="wave:other",
            links_repaired=[{"page": order_rel, "from": "a.md", "to": "../a.md"}],
        )
        records_after = collect_run_report_records(self.ws, receipt={"run_id": run_id}, verified=False)
        self.assertEqual(records_after["checks"]["links_repaired"], 2)

    def test_e2e_finalize_counts_repaired_links_in_run_report(self) -> None:
        repo = ContractRepository(REPO_ROOT)
        gateway = UnifiedJevGateway(rail_a=False)
        ks = self.ws.parent / "ks"
        with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_KEY_STORE": str(ks)}):
            KeyProvider.install(RunKeyStore(self.ws).durable_run_key())
            fc = FrameCatalog(self.ws, REPO_ROOT)
            prev_ports = app_ports.bind_ports(frame_catalog=fc)
            try:
                pages = materialize_valid_pipeline_evidence(
                    self.ws,
                    contracts_repo=repo,
                    jev_gateway=gateway,
                    frame_catalog=fc,
                    asset_resolver=AssetResolver(self.ws, REPO_ROOT),
                    run_id="run-e2e-links",
                )
            finally:
                if prev_ports.get("frame_catalog") is not None:
                    app_ports.bind_ports(frame_catalog=prev_ports["frame_catalog"])
            # Re-commit one page via commit_job_output with a leading <think> and an extra '../' link.
            target = pages[0]
            target_rel = target.relative_to(self.ws).as_posix()
            other_rel = pages[1].relative_to(self.ws).as_posix()
            other_tail = other_rel[len("architecture/") :]
            from architect_framework.application.stages.stage3_wave import Stage3WaveAuthoringService, WaveJob

            author = Stage3WaveAuthoringService(
                self.ws,
                lease_mgr=None,
                contracts_repo=repo,
                asset_resolver=AssetResolver(self.ws, REPO_ROOT),
                frame_catalog=FrameCatalog(self.ws, REPO_ROOT),
            )
            preview = json.loads(layout_for(self.ws).path("tree_preview").read_text(encoding="utf-8"))
            node = next(n for n in preview["nodes"] if n["path"] == target_rel)
            job = WaveJob(
                job_id="wave:norm_test",
                wave_id="W_norm",
                target_path=target_rel,
                agent_id=node["owner_skill"],
                page_class=node["page_class"],
                template_identity="",
                write_scopes=[target_rel],
                lease_ticket=author.lease_mgr.mint_lease("run-e2e-links", "wave:norm_test", node["owner_skill"], "", [target_rel]),
            )
            patched_body = "<think>reasoning</think>\n" + target.read_text(encoding="utf-8") + f"\nSee [Peer](../../../../{other_tail}).\n"
            author.commit_job_output(job, patched_body)
            pass_critic(self.ws, repo)

            svc = Stage4VerificationService(self.ws, contracts_repo=repo, gateway=gateway, key_provider=KeyProvider.get_run_key())
            receipt = svc.finalize_and_sign_receipt("run-e2e-links")
            self.assertEqual(receipt.dag_status, "PASS")
            self.assertEqual(svc.verify_completion_receipt()["verdict"], "VERIFIED")
        report_text = (self.ws / RUN_REPORT_REL).read_text(encoding="utf-8")
        self.assertIn("| Links repaired | 1 |", report_text)


if __name__ == "__main__":
    unittest.main()
