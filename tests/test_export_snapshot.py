"""Offline snapshot export (M7-05, tier T2): static, read-only, hashed, marked NOT_LIVE, redacted."""

from __future__ import annotations

import json
import re
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from architect_framework.application.export_snapshot import export_snapshot, verify_snapshot
from architect_framework.application.stages.repair_impact import iter_architecture_pages
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import AafError, PipelineError, SecurityError
from tests.e2e.critic_worker import finalize_after_critic
from tests.e2e.gj5_support import contexts_of
from tests.e2e.host_driver import HostDriver
from tests.e2e.projects import materialize, seed_rest_backend_contract
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS, tree_of

NOW = datetime(2026, 11, 14, 12, 0, 0, tzinfo=timezone.utc)
MARKER = layout_for(Path(".")).redaction_marker
SECRET = "api_key = '" + "k" * 40 + "'"
PRIVATE_KEY = (
    "-----BEGIN RSA "
    "PRIVATE KEY-----\nMIIBOgIBAAJBAKj34GkxFhD90vcNLYLInFEX6Ppy1tPf9Cnzj4p4WGeKLs1Pt8Qu\n"
    "-----END RSA "
    "PRIVATE KEY-----"
)
FORBIDDEN_HTML = re.compile(r"<script|<link|<iframe|<img|<form|src=|href=\"https?:", re.IGNORECASE)


def drive(base: Path, stop: str | None) -> Path:
    project = seed_rest_backend_contract(materialize("rest_backend", base), if_codegraph_absent=True)
    driver = HostDriver(
        project,
        workers=WORKERS,
        answers={"approve_tree": "approve", "contexts": contexts_of("rest_backend")},
    )
    driver.drive(goal="document this project", max_steps=30, stop_states=(stop or "STAGE4_VERIFICATION_AND_JEV",))
    if stop is None:
        finalize_after_critic(driver)
    return project


def files_of(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*") if p.is_file())


class SnapshotBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="aaf-ex-")
        cls.addClassCleanup(cls._tmp.cleanup)
        cls.base = Path(cls._tmp.name)
        cls.project = drive(cls.base / "final", None)
        cls.counter = 0

    def out(self) -> Path:
        type(self).counter += 1
        return self.base / f"snap{self.counter}"


class FinalizedExportTests(SnapshotBase):
    def test_the_snapshot_holds_pages_plan_ledger_and_receipt_status(self) -> None:
        before = tree_of(self.project)
        out = self.out()
        result = export_snapshot(self.project, out, NOW)
        self.assertEqual(tree_of(self.project), before, "the export must not touch the workspace")
        names = {p.relative_to(out).as_posix() for p in files_of(out)}
        for required in (
            "index.html",
            "header.html",
            "snapshot.json",
            "plan.json",
            "ledger-summary.json",
            "receipt-status.json",
        ):
            self.assertIn(required, names)
        pages = [n for n in names if n.startswith("pages/")]
        sources = iter_architecture_pages(self.project)
        self.assertTrue(sources)
        self.assertEqual(len(pages), len(sources))
        receipt = json.loads((out / "receipt-status.json").read_text(encoding="utf-8"))
        self.assertEqual((receipt["state"], receipt["core_assurance"]), ("FINALIZED_DONE", "PASS"))
        self.assertTrue(receipt["receipt_id"])
        self.assertNotIn("hmac_signature", json.dumps(receipt))
        self.assertIs(receipt["snapshot_verifies_receipt"], False)
        plan = json.loads((out / "plan.json").read_text(encoding="utf-8"))
        self.assertTrue(plan["nodes"])
        self.assertTrue(json.loads((out / "ledger-summary.json").read_text(encoding="utf-8"))["canonical_ledger"])
        self.assertEqual(result["page_count"], len(pages))

    def test_not_live_is_visible_and_machine_readable_everywhere(self) -> None:
        out = self.out()
        export_snapshot(self.project, out, NOW)
        manifest = json.loads((out / "snapshot.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["marker"], "NOT_LIVE")
        self.assertIs(manifest["is_receipt"], False)
        self.assertIs(manifest["is_gate"], False)
        self.assertEqual(manifest["generated_at_utc"], "2026-11-14T12:00:00Z")
        for page in out.rglob("*.html"):
            text = page.read_text(encoding="utf-8")
            self.assertIn('<meta name="aaf-snapshot" content="NOT_LIVE">', text, page.name)
            self.assertIn('data-aaf-marker="NOT_LIVE"', text, page.name)
        header = (out / "header.html").read_text(encoding="utf-8")
        self.assertIn("2026-11-14T12:00:00Z", header)
        self.assertIn(manifest["content_sha256"], header)

    def test_the_snapshot_has_no_scripts_and_no_network_references(self) -> None:
        out = self.out()
        export_snapshot(self.project, out, NOW)
        for page in out.rglob("*.html"):
            self.assertIsNone(FORBIDDEN_HTML.search(page.read_text(encoding="utf-8")), page.as_posix())

    def test_the_hash_is_stable_and_only_the_declared_timestamp_differs(self) -> None:
        first, second = self.out(), self.out()
        a = export_snapshot(self.project, first, NOW)
        b = export_snapshot(self.project, second, NOW + timedelta(days=3))
        self.assertEqual(a["content_sha256"], b["content_sha256"])
        self.assertNotEqual(a["generated_at_utc"], b["generated_at_utc"])
        differing = [
            p.relative_to(first).as_posix()
            for p in files_of(first)
            if p.read_bytes() != (second / p.relative_to(first)).read_bytes()
        ]
        self.assertEqual(sorted(differing), ["header.html", "snapshot.json"])
        self.assertEqual(verify_snapshot(first)["content_sha256"], verify_snapshot(second)["content_sha256"])

    def test_different_input_gives_a_different_hash(self) -> None:
        copy = self.base / "copy-changed"
        shutil.copytree(self.project, copy)
        page = next((copy / "architecture").rglob("*.md"))
        page.write_text(page.read_text(encoding="utf-8") + "\nOne more line.\n", encoding="utf-8")
        self.assertNotEqual(
            export_snapshot(self.project, self.out(), NOW)["content_sha256"],
            export_snapshot(copy, self.out(), NOW)["content_sha256"],
        )

    def test_a_clean_snapshot_verifies(self) -> None:
        out = self.out()
        export_snapshot(self.project, out, NOW)
        verdict = verify_snapshot(out)
        self.assertEqual((verdict["valid"], verdict["problems"]), (True, []))
        self.assertEqual(verdict["marker"], "NOT_LIVE")

    def test_tampering_is_detected(self) -> None:
        out = self.out()
        export_snapshot(self.project, out, NOW)
        page = next((out / "pages").rglob("*.html"))
        original = page.read_bytes()
        page.write_bytes(original + b"<!-- changed -->")
        self.assertFalse(verify_snapshot(out)["valid"])
        page.write_bytes(original)
        self.assertTrue(verify_snapshot(out)["valid"])
        (out / "extra.html").write_text("x", encoding="utf-8")
        self.assertTrue(any("extra.html" in p for p in verify_snapshot(out)["problems"]))
        (out / "extra.html").unlink()
        page.unlink()
        self.assertTrue(any("missing" in p for p in verify_snapshot(out)["problems"]))

    def test_a_removed_marker_or_a_forged_header_is_detected(self) -> None:
        out = self.out()
        export_snapshot(self.project, out, NOW)
        manifest_path = out / "snapshot.json"
        original = manifest_path.read_text(encoding="utf-8")
        manifest = json.loads(original)
        manifest_path.write_text(json.dumps({**manifest, "marker": "LIVE"}), encoding="utf-8")
        self.assertTrue(any("NOT_LIVE" in p for p in verify_snapshot(out)["problems"]))
        manifest_path.write_text(original, encoding="utf-8")
        header = out / "header.html"
        header.write_text(header.read_text(encoding="utf-8").replace("2026-11-14", "2020-01-01"), encoding="utf-8")
        self.assertTrue(any("header" in p for p in verify_snapshot(out)["problems"]))
        self.assertFalse(verify_snapshot(out / "does-not-exist")["valid"])


class RedactionTests(SnapshotBase):
    def test_a_credential_in_a_page_or_a_state_file_is_replaced_by_the_console_marker(self) -> None:
        copy = self.base / "copy-secret"
        shutil.copytree(self.project, copy)
        page = next((copy / "architecture").rglob("*.md"))
        page.write_text(page.read_text(encoding="utf-8") + f"\n{SECRET}\n{PRIVATE_KEY}\n", encoding="utf-8")
        out = self.out()
        export_snapshot(copy, out, NOW)
        blob = "".join(p.read_text(encoding="utf-8") for p in files_of(out))
        self.assertNotIn("k" * 40, blob)
        self.assertNotIn("BEGIN RSA " + "PRIVATE KEY", blob)
        self.assertIn(MARKER, blob)
        self.assertTrue(verify_snapshot(out)["valid"])


class RefusalTests(SnapshotBase):
    def test_it_refuses_to_write_inside_aaf(self) -> None:
        for target in (self.project / ".aaf" / "snapshot", self.project / ".aaf" / ".." / ".aaf" / "x"):
            with self.assertRaises(SecurityError):
                export_snapshot(self.project, target, NOW)
        self.assertFalse((self.project / ".aaf" / "snapshot").exists())

    def test_it_refuses_a_non_empty_folder_and_leaves_it_alone(self) -> None:
        out = self.out()
        out.mkdir()
        (out / "keep.txt").write_text("mine", encoding="utf-8")
        with self.assertRaises(SecurityError):
            export_snapshot(self.project, out, NOW)
        self.assertEqual([p.name for p in out.iterdir()], ["keep.txt"])

    def test_an_existing_empty_folder_is_accepted_and_a_file_is_refused(self) -> None:
        out = self.out()
        out.mkdir()
        export_snapshot(self.project, out, NOW)
        self.assertTrue(verify_snapshot(out)["valid"])
        target = self.out()
        target.write_text("a file", encoding="utf-8")
        with self.assertRaises(SecurityError):
            export_snapshot(self.project, target, NOW)

    def test_it_refuses_a_workspace_without_a_run_and_a_naive_timestamp(self) -> None:
        empty = self.base / "no-run"
        empty.mkdir()
        with self.assertRaises(PipelineError):
            export_snapshot(empty, self.out(), NOW)
        with self.assertRaises(AafError):
            export_snapshot(self.project, self.out(), datetime(2026, 11, 14, 12, 0, 0))


class AnyStateTests(unittest.TestCase):
    def test_a_run_waiting_for_tree_approval_exports_with_no_receipt(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aaf-ex-") as tmp:
            base = Path(tmp)
            project = drive(base / "mid", "STAGE2_AWAITING_TREE_APPROVAL")
            out = base / "snap"
            export_snapshot(project, out, NOW)
            receipt = json.loads((out / "receipt-status.json").read_text(encoding="utf-8"))
            self.assertEqual(receipt["state"], "STAGE2_AWAITING_TREE_APPROVAL")
            self.assertEqual(receipt["receipt_status"], "NO_RECEIPT")
            self.assertTrue(verify_snapshot(out)["valid"])
            self.assertEqual(json.loads((out / "snapshot.json").read_text(encoding="utf-8"))["marker"], "NOT_LIVE")


class LayoutDeclaredSnapshotTests(unittest.TestCase):
    """P02-07: the redaction marker and the document roots come from `workspace-layout.yml`, not from `console-runtime.yml`."""

    BASELINE_CONTENT_SHA256 = "86b8a4eacdfb44349e85e5d4f6df08ecf8715509e3361922105c0ca91ec31123"  # export of the fixture at cf57a94 + P02-06

    def _fixture(self, base: Path) -> Path:
        ws = base / "ws"
        (ws / ".aaf").mkdir(parents=True)
        (ws / ".aaf" / "pipeline-state.json").write_text(json.dumps({"state": "STAGE3_WAVE_AUTHORING"}), encoding="utf-8")
        pages = [
            ("architecture/overview.md", "# Overview\n" + SECRET + "\n"),
            ("architecture/sub/deep.md", "# Deep\ntext\n"),
            ("documents/note.md", "# Note\nbody\n"),
            ("elsewhere/ignored.md", "# Not a declared root\n"),
        ]
        for rel, text in pages:
            (ws / rel).parent.mkdir(parents=True, exist_ok=True)
            (ws / rel).write_text(text, encoding="utf-8")
        return ws

    def test_the_layout_declares_the_roots_and_the_marker(self) -> None:
        from architect_framework.application.workspace_layout import layout_for

        with tempfile.TemporaryDirectory() as tmp:
            layout = layout_for(tmp)
            self.assertEqual(layout.document_roots, ("architecture", "documents"))
            self.assertEqual(layout.redaction_marker, MARKER)

    def test_the_export_of_the_fixture_is_byte_identical_to_the_baseline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            ws = self._fixture(base)
            export_snapshot(ws, base / "out", NOW)
            manifest = json.loads((base / "out" / "snapshot.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["content_sha256"], self.BASELINE_CONTENT_SHA256)
            names = sorted(p.relative_to(base / "out").as_posix() for p in files_of(base / "out"))
            self.assertIn("pages/documents/note.md.html", names)
            self.assertFalse([n for n in names if "ignored" in n])
            self.assertNotIn("k" * 40, (base / "out" / "pages" / "overview.md.html").read_text(encoding="utf-8"))
            self.assertIn(MARKER, (base / "out" / "pages" / "overview.md.html").read_text(encoding="utf-8"))

    def test_no_console_runtime_contract_is_loaded_outside_the_console(self) -> None:
        import ast

        offenders = []
        root = Path(__file__).resolve().parent.parent
        for path in sorted((root / "architect_framework").rglob("*.py")) + sorted((root / "scripts").glob("*.py")):
            rel = path.relative_to(root).as_posix()
            if rel.startswith("architect_framework/console/") or rel == "architect_framework/interfaces/console_composition.py":  # the Console (SPEC_01 S01.1)
                continue
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "load" and node.args:
                    arg = node.args[0]
                    if isinstance(arg, ast.Constant) and arg.value == "console-runtime":
                        offenders.append(f"{rel}:{node.lineno}")
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
