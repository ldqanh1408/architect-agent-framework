"""SPEC_12 S12.1 #14 (P09-09): Data retention, portable secret-free snapshot export/verify, typed errors, and write footprint."""

from __future__ import annotations

import builtins
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

import yaml

from architect_framework.application.export_snapshot import (
    HEADER,
    MANIFEST,
    MARKER,
    export_snapshot,
    verify_snapshot,
)
from architect_framework.application.kernel.atomic_commit import extended
from architect_framework.application.kernel.trust_root import KeyPolicy
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import PipelineError, SchemaError, SecurityError, StateCorruptError
from architect_framework.interfaces.cli.main import _parser as cli_parser
from architect_framework.interfaces.cli.main import main as cli_entry

NOW = datetime(2026, 11, 22, 12, 0, 0, tzinfo=timezone.utc)
ROOT = Path(__file__).resolve().parent.parent
DATA_DOC = ROOT / "docs" / "operator" / "DATA.md"
LINK_RE = re.compile(r"\[[^\]]*\]\(([^)#\s]+)(?:#[^)]*)?\)")
FENCE_RE = re.compile(r"```[a-z]*\n(.*?)```", re.DOTALL)
VALUE_FLAGS = {"--workspace", "--harness", "--goal", "--profile", "--question-id", "--answer", "--out"}


def _fake_api_key() -> str:
    return "api_key = '" + "k" * 40 + "'"


def _fake_jev_key() -> str:
    return "JEV_API_KEY=" + "j" * 32


def _fake_private_key() -> str:
    return (
        "-----BEGIN RSA "
        "PRIVATE KEY-----\nMIIBOgIBAAJBAKj34GkxFhD90vcNLYLInFEX6Ppy1tPf9Cnzj4p4WGeKLs1Pt8Qu\n"
        "-----END RSA "
        "PRIVATE KEY-----"
    )


def _make_junction(link_path: Path, target_dir: Path) -> None:
    """Create a real directory junction on Windows (no admin needed) or symlink on POSIX."""
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target_dir), str(link_path))
        return
    os.symlink(target_dir, link_path, target_is_directory=True)


def _cleanup_tree(root: Path) -> None:
    io_root = extended(root)
    if not io_root.exists():
        return
    for dirpath, dirnames, filenames in os.walk(io_root, topdown=True):
        for name in list(dirnames):
            cand = Path(dirpath) / name
            if cand.is_symlink() and not getattr(cand, "is_junction", lambda: False)():
                cand.unlink()
                dirnames.remove(name)
            elif getattr(cand, "is_junction", lambda: False)():
                cand.rmdir()
                dirnames.remove(name)
        for name in list(filenames):
            cand = Path(dirpath) / name
            if cand.is_symlink():
                cand.unlink()
    shutil.rmtree(io_root, ignore_errors=False)


def _tree_snapshot(root: Path) -> dict[str, bytes]:
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file() and not p.is_symlink()
    }


def _recompute_snapshot_hashes(snap_dir: Path) -> None:
    """Recompute snapshot.json file hashes, content_sha256, and header.html after modifying a test fixture."""
    from architect_framework.application.export_snapshot import _content_sha256, _header

    io_snap = extended(snap_dir)
    manifest_path = io_snap / MANIFEST
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    hashes: dict[str, str] = {}
    for dirpath, _dirnames, filenames in os.walk(io_snap, followlinks=False):
        for fname in sorted(filenames):
            p = Path(dirpath) / fname
            rel = p.relative_to(io_snap).as_posix()
            if rel in (MANIFEST, HEADER):
                continue
            hashes[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    manifest["files"] = {k: hashes[k] for k in sorted(hashes)}
    manifest["content_sha256"] = _content_sha256(hashes)
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (io_snap / HEADER).write_text(_header(manifest), encoding="utf-8")


def _run_cli(argv: list[str]) -> tuple[int, dict]:
    buf = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
        rc = cli_entry(argv)
    return rc, json.loads(buf.getvalue())


class SnapshotRetentionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.base = Path(tempfile.mkdtemp(prefix="aaf-p0909-")).resolve()
        self.addCleanup(_cleanup_tree, self.base)

    def _make_workspace(self, name: str = "ws", *, with_run_report: bool = True) -> Path:
        ws = self.base / name
        aaf = ws / ".aaf"
        aaf.mkdir(parents=True)
        (aaf / "pipeline-state.json").write_text(
            json.dumps({"state": "FINALIZED_DONE", "run_id": "run-001"}), encoding="utf-8"
        )
        (aaf / "tree-preview.json").write_text(
            json.dumps({"approved": True, "node_count": 2, "digest": "abc123", "nodes": ["architecture/overview.md"]}),
            encoding="utf-8",
        )
        (aaf / "canonical-architecture-ledger.json").write_text(
            json.dumps({"entities": [{"id": "svc-orders"}], "apis": []}), encoding="utf-8"
        )
        (aaf / "coverage-ledger.json").write_text(
            json.dumps({"status": "PASS", "metrics": {"coverage": 1.0}}), encoding="utf-8"
        )
        (aaf / "completion-receipt.json").write_text(
            json.dumps(
                {
                    "status": "FINALIZED",
                    "receipt_id": "rcpt-001",
                    "core_assurance": "PASS",
                    "specialist_assurance": "PASS",
                    "attestation_level": "L2",
                    "verified_pages": 2,
                    "timestamp": "2026-11-22T12:00:00Z",
                }
            ),
            encoding="utf-8",
        )
        for rel, body in (
            ("architecture/overview.md", "# Overview\nOrders service.\n"),
            ("architecture/sub/api.md", "# API\nGET /orders\n"),
            ("documents/note.md", "# Notes\nDesign note.\n"),
        ):
            target = ws / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(body, encoding="utf-8")
        if with_run_report:
            (ws / "architecture" / "RUN-REPORT.md").write_text(
                "<!-- GENERATED by architect-runtime finalize -->\n# Run report\nResult: VERIFIED.\n",
                encoding="utf-8",
            )
        return ws

    def test_portable_snapshot_verifies_after_move_and_workspace_deletion_and_cli_roundtrip(self) -> None:
        ws = self._make_workspace("portable-ws", with_run_report=True)
        snap_a = self.base / "snap-export"
        rc, out_doc = _run_cli(["--workspace", str(ws), "snapshot", "export", "--out", str(snap_a)])
        self.assertEqual(rc, 0)
        self.assertEqual(out_doc["status"], "EXPORTED_NOT_LIVE")
        self.assertIs(out_doc["live_verification"], False)
        self.assertEqual(out_doc["result"]["page_count"], 3)
        self.assertTrue((snap_a / "run-report.html").is_file())
        self.assertFalse((snap_a / "pages" / "RUN-REPORT.md.html").exists())

        # Portability: no absolute workspace or destination paths inside any exported file.
        ws_posix = ws.as_posix()
        snap_posix = snap_a.as_posix()
        for file_path in sorted(p for p in snap_a.rglob("*") if p.is_file()):
            text = file_path.read_text(encoding="utf-8")
            self.assertNotIn(str(ws), text, file_path.name)
            self.assertNotIn(ws_posix, text, file_path.name)
            self.assertNotIn(str(snap_a), text, file_path.name)
            self.assertNotIn(snap_posix, text, file_path.name)

        # Move snapshot to another location AND delete .aaf/ + architecture/ from the workspace.
        moved = self.base / "relocated" / "portable-copy"
        moved.parent.mkdir(parents=True)
        shutil.move(str(snap_a), str(moved))
        shutil.rmtree(ws / ".aaf")
        shutil.rmtree(ws / "architecture")

        rc_verify, verdict = _run_cli(["snapshot", "verify", str(moved)])
        self.assertEqual(rc_verify, 0)
        self.assertEqual(verdict["status"], "PASS")
        self.assertIs(verdict["valid"], True)
        self.assertEqual(verdict["problems"], [])
        self.assertIs(verdict["live_verification"], False)
        self.assertEqual(verdict["content_sha256"], out_doc["result"]["content_sha256"])

    def test_export_handles_run_report_outside_pages_and_verifies(self) -> None:
        ws = self._make_workspace("report-ws", with_run_report=True)
        fake_key = _fake_api_key()
        (ws / "architecture" / "RUN-REPORT.md").write_text(
            f"# Run report\nLeaked: {fake_key}\n", encoding="utf-8"
        )
        out = self.base / "snap-report"
        res = export_snapshot(ws, out, NOW)
        self.assertEqual(res["page_count"], 3)
        self.assertFalse((out / "pages" / "RUN-REPORT.md.html").exists())
        report_html = (out / "run-report.html").read_text(encoding="utf-8")
        self.assertIn(f'<meta name="aaf-snapshot" content="{MARKER}">', report_html)
        self.assertIn(f'data-aaf-marker="{MARKER}"', report_html)
        self.assertNotIn("k" * 40, report_html)
        self.assertIn(layout_for(ws).redaction_marker, report_html)
        self.assertIn('href="run-report.html"', (out / "index.html").read_text(encoding="utf-8"))
        manifest = json.loads((out / MANIFEST).read_text(encoding="utf-8"))
        self.assertIn("run-report.html", manifest["files"])
        self.assertNotIn("pages/RUN-REPORT.md.html", manifest["files"])
        self.assertEqual(verify_snapshot(out)["problems"], [])

        # Without RUN-REPORT.md, no run-report.html or link is emitted.
        ws_no_report = self._make_workspace("no-report-ws", with_run_report=False)
        out_no_report = self.base / "snap-no-report"
        export_snapshot(ws_no_report, out_no_report, NOW)
        self.assertFalse((out_no_report / "run-report.html").exists())
        self.assertNotIn("run-report.html", (out_no_report / "index.html").read_text(encoding="utf-8"))
        self.assertTrue(verify_snapshot(out_no_report)["valid"])

    def test_export_excludes_secret_paths_without_opening_and_excludes_secrets_json(self) -> None:
        ws = self._make_workspace("secret-ws", with_run_report=True)
        stored_secret = "sk-fake-" + "z" * 36
        (ws / ".aaf" / "secrets.json").write_text(
            json.dumps({"jev_api_key": stored_secret, "decision_api_key": "dk-fake-" + "q" * 36}),
            encoding="utf-8",
        )
        secret_files = [
            ws / "architecture" / "db_credentials.md",
            ws / "documents" / "aws_credentials.md",
            ws / "documents" / ".env",
            ws / "documents" / "prod.key",
        ]
        for sf in secret_files:
            sf.write_text(f"SECRET_BODY={stored_secret}\n{_fake_jev_key()}\n", encoding="utf-8")
        # Also inject credentials into a regular page and state file to verify redaction.
        (ws / "architecture" / "overview.md").write_text(
            f"# Overview\n{_fake_api_key()}\n{_fake_private_key()}\n", encoding="utf-8"
        )
        (ws / ".aaf" / "tree-preview.json").write_text(
            json.dumps({"approved": True, "node_count": 1, "digest": "d1", "nodes": [_fake_jev_key()]}),
            encoding="utf-8",
        )

        opened_paths: list[str] = []
        real_open = builtins.open

        def spy_open(file, *args, **kwargs):
            if isinstance(file, (str, os.PathLike)):
                opened_paths.append(os.fspath(file).replace("\\", "/").lower())
            return real_open(file, *args, **kwargs)

        out = self.base / "snap-secret-clean"
        with mock.patch("builtins.open", side_effect=spy_open):
            export_snapshot(ws, out, NOW)

        for forbidden_name in ("secrets.json", "db_credentials.md", "aws_credentials.md", ".env", "prod.key"):
            self.assertFalse(
                any(p.endswith("/" + forbidden_name) or p == forbidden_name for p in opened_paths),
                f"export_snapshot must never open secret path {forbidden_name}",
            )
        all_rel = [p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()]
        self.assertFalse(any("credentials" in r or "secrets.json" in r or ".env" in r for r in all_rel))
        blob = "".join(p.read_text(encoding="utf-8") for p in out.rglob("*") if p.is_file())
        self.assertNotIn(stored_secret, blob)
        self.assertNotIn("k" * 40, blob)
        self.assertNotIn("j" * 32, blob)
        self.assertNotIn("BEGIN RSA " + "PRIVATE KEY", blob)
        self.assertIn(layout_for(ws).redaction_marker, blob)
        self.assertEqual(verify_snapshot(out)["problems"], [])

    def test_export_refuses_symlink_or_junction_target_and_unc_and_traversal_with_typed_error(self) -> None:
        ws = self._make_workspace("guard-ws", with_run_report=False)
        outside = self.base / "outside-target"
        outside.mkdir()
        (outside / "leak.md").write_text("# Leaked\n", encoding="utf-8")

        # Inside .aaf -> ERR-SNAPSHOT-INSIDE-AAF
        with self.assertRaises(SecurityError) as exc_aaf:
            export_snapshot(ws, ws / ".aaf" / "snap", NOW)
        self.assertEqual(exc_aaf.exception.code, "ERR-SNAPSHOT-INSIDE-AAF")

        # Inside .aaf via junction -> ERR-SNAPSHOT-INSIDE-AAF; junctioned .aaf even to external out -> ERR-UNAUTHORIZED-WRITE
        ws_junc = self.base / "ws-aaf-junc"
        ws_junc.mkdir()
        outside_aaf = self.base / "outside-aaf"
        outside_aaf.mkdir()
        (outside_aaf / "pipeline-state.json").write_text(json.dumps({"state": "FINALIZED_DONE"}), encoding="utf-8")
        _make_junction(ws_junc / ".aaf", outside_aaf)
        with self.assertRaises(SecurityError) as exc_aaf_junc:
            export_snapshot(ws_junc, outside_aaf / "snap", NOW)
        self.assertEqual(exc_aaf_junc.exception.code, "ERR-SNAPSHOT-INSIDE-AAF")
        with self.assertRaises(SecurityError) as exc_aaf_ext:
            export_snapshot(ws_junc, self.base / "safe-out-junc-aaf", NOW)
        self.assertEqual(exc_aaf_ext.exception.code, "ERR-UNAUTHORIZED-WRITE")

        # Traversal, UNC, device, null-byte, and junction target -> ERR-UNAUTHORIZED-WRITE
        link_out = self.base / "link-out"
        _make_junction(link_out, outside)
        bad_targets: list[Path | str] = [
            ws / ".." / "escaped-snap",
            "\\\\evil-server\\share\\snap",
            "\\\\.\\CON",
            str(self.base / "bad\x00snap"),
            link_out,
            link_out / "nested",
        ]
        for bad in bad_targets:
            with self.assertRaises(SecurityError, msg=f"expected SecurityError for {bad!r}") as exc_bad:
                export_snapshot(ws, bad, NOW)
            self.assertEqual(exc_bad.exception.code, "ERR-UNAUTHORIZED-WRITE")

        # Junction inside architecture/ -> refused with ERR-UNAUTHORIZED-WRITE and nothing written
        _make_junction(ws / "architecture" / "escape_dir", outside)
        clean_out = self.base / "must-stay-empty"
        with self.assertRaises(SecurityError) as exc_src_link:
            export_snapshot(ws, clean_out, NOW)
        self.assertEqual(exc_src_link.exception.code, "ERR-UNAUTHORIZED-WRITE")
        self.assertFalse(clean_out.exists())

        # Typed errors for naive timestamp, missing run, non-empty destination
        with self.assertRaises(SchemaError) as exc_ts:
            export_snapshot(ws, self.base / "ts-out", datetime(2026, 11, 22, 12, 0, 0))
        self.assertEqual(exc_ts.exception.code, "ERR-SNAPSHOT-TIMESTAMP")

        no_run = self.base / "no-run"
        no_run.mkdir()
        with self.assertRaises(PipelineError) as exc_no_run:
            export_snapshot(no_run, self.base / "no-run-out", NOW)
        self.assertEqual(exc_no_run.exception.code, "ERR-SNAPSHOT-NO-RUN")

        non_empty = self.base / "non-empty"
        non_empty.mkdir()
        (non_empty / "keep.txt").write_text("keep", encoding="utf-8")
        ws_clean = self._make_workspace("clean-ws", with_run_report=False)
        with self.assertRaises(SecurityError) as exc_ne:
            export_snapshot(ws_clean, non_empty, NOW)
        self.assertEqual(exc_ne.exception.code, "ERR-SNAPSHOT-NOT-EMPTY")

    def test_export_refuses_corrupt_state_json_with_typed_state_corrupt_error(self) -> None:
        for state_file in ("pipeline-state.json", "completion-receipt.json", "tree-preview.json"):
            ws = self._make_workspace(f"corrupt-{state_file.split('.')[0]}", with_run_report=False)
            (ws / ".aaf" / state_file).write_text("{truncated-json", encoding="utf-8")
            out = self.base / f"out-{state_file}"
            with self.assertRaises(StateCorruptError, msg=state_file) as exc:
                export_snapshot(ws, out, NOW)
            self.assertEqual(exc.exception.code, "ERR-STATE-CORRUPT")
            self.assertFalse(out.exists())

        ws_cli = self._make_workspace("corrupt-cli", with_run_report=False)
        (ws_cli / ".aaf" / "pipeline-state.json").write_text("{bad", encoding="utf-8")
        rc, doc = _run_cli(["--workspace", str(ws_cli), "snapshot", "export", "--out", str(self.base / "cli-corrupt")])
        self.assertEqual(rc, 1)
        self.assertEqual(doc["status"], "ERROR")
        self.assertEqual(doc["code"], "ERR-STATE-CORRUPT")

    def test_export_refuses_symlinked_state_file_to_secrets_json(self) -> None:
        ws = self._make_workspace("symlink-state-ws", with_run_report=False)
        secrets_path = ws / ".aaf" / "secrets.json"
        secrets_path.write_text(json.dumps({"jev_api_key": "sk-fake-" + "a" * 36}), encoding="utf-8")
        state_path = ws / ".aaf" / "pipeline-state.json"
        state_path.unlink()
        try:
            os.symlink(secrets_path, state_path)
            symlink_created = True
        except OSError:
            symlink_created = False
            state_path.write_text(json.dumps({"state": "FINALIZED_DONE"}), encoding="utf-8")

        out = self.base / "out-symlink-state"
        if symlink_created:
            with self.assertRaises(SecurityError) as exc:
                export_snapshot(ws, out, NOW)
            self.assertEqual(exc.exception.code, "ERR-UNAUTHORIZED-WRITE")
        else:
            real_is_symlink = Path.is_symlink

            def fake_is_symlink(p: Path) -> bool:
                return p.name == "pipeline-state.json" or real_is_symlink(p)

            with mock.patch.object(Path, "is_symlink", autospec=True, side_effect=fake_is_symlink):
                with self.assertRaises(SecurityError) as exc:
                    export_snapshot(ws, out, NOW)
            self.assertEqual(exc.exception.code, "ERR-UNAUTHORIZED-WRITE")
        self.assertFalse(out.exists())

    def test_verify_refuses_path_boundary_attacks_via_path_guard(self) -> None:
        ws = self._make_workspace("verify-guard-ws", with_run_report=True)
        snap = self.base / "snap-valid"
        export_snapshot(ws, snap, NOW)

        # Unsafe root paths -> SecurityError(ERR-UNAUTHORIZED-WRITE)
        link_root = self.base / "snap-link"
        _make_junction(link_root, snap)
        for bad_root in (
            "\\\\evil-server\\share\\snap",
            "\\\\.\\CON",
            snap / ".." / "snap-valid",
            link_root,
        ):
            with self.assertRaises(SecurityError, msg=f"bad_root={bad_root!r}") as exc:
                verify_snapshot(bad_root)
            self.assertEqual(exc.exception.code, "ERR-UNAUTHORIZED-WRITE")

        # Malicious declared paths in snapshot.json -> SecurityError(ERR-UNAUTHORIZED-WRITE)
        for bad_entries in (
            {"../outside.txt": "0" * 64},
            {"/etc/passwd": "0" * 64},
            {"pages/Overview.md.html": "0" * 64, "pages/overview.md.html": "1" * 64},
        ):
            copy_dir = self.base / f"bad-manifest-{abs(hash(tuple(bad_entries)))}"
            shutil.copytree(snap, copy_dir)
            mpath = copy_dir / MANIFEST
            manifest = json.loads(mpath.read_text(encoding="utf-8"))
            manifest["files"] = {**manifest["files"], **bad_entries}
            mpath.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            with self.assertRaises(SecurityError, msg=f"bad_entries={bad_entries!r}") as exc_m:
                verify_snapshot(copy_dir)
            self.assertEqual(exc_m.exception.code, "ERR-UNAUTHORIZED-WRITE")

        # Junction directory planted inside snapshot -> SecurityError(ERR-UNAUTHORIZED-WRITE)
        outside = self.base / "outside-snap"
        outside.mkdir()
        (outside / "pwn.html").write_text("x", encoding="utf-8")
        junc_copy = self.base / "snap-with-junc"
        shutil.copytree(snap, junc_copy)
        _make_junction(junc_copy / "pages" / "escape", outside)
        with self.assertRaises(SecurityError) as exc_j:
            verify_snapshot(junc_copy)
        self.assertEqual(exc_j.exception.code, "ERR-UNAUTHORIZED-WRITE")

    def test_verify_detects_unredacted_secrets_secret_files_forbidden_html_bad_schema_and_missing_marker(self) -> None:
        ws = self._make_workspace("verify-content-ws", with_run_report=True)
        base_snap = self.base / "snap-base"
        export_snapshot(ws, base_snap, NOW)

        # 1. Bad schema
        s_schema = self.base / "snap-bad-schema"
        shutil.copytree(base_snap, s_schema)
        mpath = s_schema / MANIFEST
        m = json.loads(mpath.read_text(encoding="utf-8"))
        m["schema"] = "aaf-snapshot/v999"
        mpath.write_text(json.dumps(m, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        v_schema = verify_snapshot(s_schema)
        self.assertFalse(v_schema["valid"])
        self.assertTrue(any("schema" in p.lower() for p in v_schema["problems"]))

        # 2. Unredacted credential even with recomputed manifest hashes
        s_cred = self.base / "snap-unredacted"
        shutil.copytree(base_snap, s_cred)
        page = s_cred / "pages" / "overview.md.html"
        page.write_text(page.read_text(encoding="utf-8") + f"\n<!-- {_fake_api_key()} -->\n", encoding="utf-8")
        _recompute_snapshot_hashes(s_cred)
        v_cred = verify_snapshot(s_cred)
        self.assertFalse(v_cred["valid"])
        self.assertTrue(any("credential" in p.lower() for p in v_cred["problems"]))

        # 2b. Unredacted credential crafted in snapshot.json / header.html -> detected
        s_mcred = self.base / "snap-manifest-cred"
        shutil.copytree(base_snap, s_mcred)
        m_cred = json.loads((s_mcred / MANIFEST).read_text(encoding="utf-8"))
        m_cred["generated_at_utc"] = _fake_jev_key()
        (s_mcred / MANIFEST).write_text(json.dumps(m_cred, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        _recompute_snapshot_hashes(s_mcred)
        v_mcred = verify_snapshot(s_mcred)
        self.assertFalse(v_mcred["valid"])
        self.assertTrue(any("credential" in p.lower() for p in v_mcred["problems"]))

        # 3. Secret-named files dropped in snapshot are flagged WITHOUT being opened
        s_secfile = self.base / "snap-secret-file"
        shutil.copytree(base_snap, s_secfile)
        (s_secfile / ".env").write_text("TOP_SECRET=1\n", encoding="utf-8")
        (s_secfile / "secrets.json").write_text('{"jev_api_key":"x"}\n', encoding="utf-8")
        opened: list[str] = []
        real_open = builtins.open

        def spy_open(file, *args, **kwargs):
            if isinstance(file, (str, os.PathLike)):
                opened.append(os.fspath(file).replace("\\", "/").lower())
            return real_open(file, *args, **kwargs)

        with mock.patch("builtins.open", side_effect=spy_open):
            v_secfile = verify_snapshot(s_secfile)
        self.assertFalse(v_secfile["valid"])
        self.assertTrue(any(".env" in p for p in v_secfile["problems"]))
        self.assertTrue(any("secrets.json" in p for p in v_secfile["problems"]))
        self.assertFalse(any(p.endswith("/.env") or p.endswith("/secrets.json") for p in opened))

        # 4. Forbidden HTML / network ref even with recomputed hashes
        s_html = self.base / "snap-forbidden-html"
        shutil.copytree(base_snap, s_html)
        p_html = s_html / "pages" / "overview.md.html"
        p_html.write_text(
            p_html.read_text(encoding="utf-8").replace("</body>", '<a href="https://evil.example">x</a></body>'),
            encoding="utf-8",
        )
        _recompute_snapshot_hashes(s_html)
        v_html = verify_snapshot(s_html)
        self.assertFalse(v_html["valid"])
        self.assertTrue(any("forbidden html" in p.lower() or "network" in p.lower() for p in v_html["problems"]))

        # 5. Missing NOT_LIVE marker in HTML page even with recomputed hashes
        s_marker = self.base / "snap-missing-marker"
        shutil.copytree(base_snap, s_marker)
        p_m = s_marker / "pages" / "overview.md.html"
        p_m.write_text(p_m.read_text(encoding="utf-8").replace(MARKER, "LIVE"), encoding="utf-8")
        _recompute_snapshot_hashes(s_marker)
        v_marker = verify_snapshot(s_marker)
        self.assertFalse(v_marker["valid"])
        self.assertTrue(any(MARKER in p for p in v_marker["problems"]))

        # 6. Invalid UTF-8 bytes in header.html -> clean invalid verdict, no crash
        s_bin = self.base / "snap-bad-utf8"
        shutil.copytree(base_snap, s_bin)
        (s_bin / HEADER).write_bytes(b"\xff\xfe\x00\x01")
        v_bin = verify_snapshot(s_bin)
        self.assertFalse(v_bin["valid"])
        self.assertTrue(any(HEADER in p for p in v_bin["problems"]))

        # 7. CLI verify returns exit 1 and status FAIL on invalid snapshot
        rc, doc = _run_cli(["snapshot", "verify", str(s_schema)])
        self.assertEqual(rc, 1)
        self.assertEqual(doc["status"], "FAIL")
        self.assertIs(doc["valid"], False)
        self.assertTrue(doc["problems"])

    def test_no_delete_command_and_data_doc_covers_s12_1_14_contract(self) -> None:
        # No delete/purge/wipe/destroy subcommand in CLI.
        parser = cli_parser()
        subparsers_action = next(a for a in parser._actions if getattr(a, "choices", None) and isinstance(a.choices, dict))
        subcommands = set(subparsers_action.choices)
        for forbidden in ("delete", "rm", "remove", "purge", "wipe", "destroy", "clean"):
            self.assertNotIn(forbidden, subcommands)

        # docs/operator/DATA.md exists and documents every S12.1 #14 clause.
        self.assertTrue(DATA_DOC.is_file(), "docs/operator/DATA.md is missing")
        text = DATA_DOC.read_text(encoding="utf-8")
        for required_phrase in (
            "snapshot export",
            "snapshot verify",
            "NOT_LIVE",
            ".aaf/",
            "architecture/",
            "~/.aaf/",
            "AAF_KEY_STORE",
            "cordis.patch.yml",
            ".aaf-backup",
            "run-report.html",
        ):
            self.assertIn(required_phrase, text, f"DATA.md missing {required_phrase!r}")
        self.assertRegex(text, re.compile(r"no\s+delete\s+command", re.IGNORECASE))

        # Every relative link in DATA.md resolves.
        for target in LINK_RE.findall(text):
            if "://" in target or target.startswith("mailto:"):
                continue
            self.assertTrue((DATA_DOC.parent / target).exists(), f"DATA.md links to missing {target}")

        # Every ERR-* code named in DATA.md exists in contracts/error-catalog.yml.
        catalog = yaml.safe_load((ROOT / "contracts" / "error-catalog.yml").read_text(encoding="utf-8"))["errors"]
        named_codes = set(re.findall(r"ERR-[A-Z0-9-]+[A-Z0-9]", text))
        self.assertTrue(named_codes, "DATA.md should document snapshot error codes")
        for code in named_codes:
            self.assertIn(code, catalog, f"DATA.md names unknown error code {code}")

        # Every architect-cli command in fenced code blocks uses a real subcommand.
        for block in FENCE_RE.findall(text):
            for line in (ln.strip() for ln in block.splitlines()):
                if line.startswith("architect-cli "):
                    tokens = line.split()[1:]
                    cmd = None
                    while tokens:
                        tok = tokens.pop(0)
                        if tok in VALUE_FLAGS:
                            tokens = tokens[1:]
                        elif not tok.startswith("-"):
                            cmd = tok
                            break
                    self.assertIn(cmd, subcommands, f"DATA.md uses unknown CLI subcommand in: {line}")

    def test_write_footprint_stays_within_declared_locations(self) -> None:
        ws = self._make_workspace("footprint-ws", with_run_report=True)
        fake_home = self.base / "fake-home"
        fake_home.mkdir()
        out = self.base / "snap-footprint"

        before_ws = _tree_snapshot(ws)
        before_home = _tree_snapshot(fake_home)
        before_base_entries = {p.name for p in self.base.iterdir()}

        with mock.patch.dict(os.environ, {"HOME": str(fake_home), "USERPROFILE": str(fake_home)}):
            export_snapshot(ws, out, NOW)
            verdict = verify_snapshot(out)

        self.assertTrue(verdict["valid"])
        self.assertEqual(_tree_snapshot(ws), before_ws, "export/verify must not modify workspace")
        self.assertEqual(_tree_snapshot(fake_home), before_home, "export/verify must not write to ~/.aaf or HOME")
        after_base_entries = {p.name for p in self.base.iterdir()}
        self.assertEqual(after_base_entries - before_base_entries, {"snap-footprint"})

        # Receipt key store (S08.2, S12.1 #14) never accepts a relative/cwd path.
        with self.assertRaises(SecurityError) as exc_ks:
            KeyPolicy().key_dir("ws123", env={"AAF_KEY_STORE": "relative/keys"})
        self.assertEqual(exc_ks.exception.code, "ERR-UNAUTHORIZED-WRITE")
        self.assertTrue(DATA_DOC.is_file(), "DATA.md must document the write footprint")

    def test_export_and_verify_support_extended_and_over_260_char_paths(self) -> None:
        ws = self._make_workspace("long-ws", with_run_report=True)

        # 1. Extended (\\?\ on Windows) local targets for export and verify, plus extended refusal inside .aaf/
        ext_target = extended(self.base / "ext-snap")
        ext_res = export_snapshot(ws, ext_target, NOW)
        self.assertEqual(ext_res["page_count"], 3)
        self.assertEqual(ext_res["out_dir"], str((self.base / "ext-snap").resolve()))
        v_ext = verify_snapshot(ext_target)
        self.assertIs(v_ext["valid"], True)
        self.assertEqual(v_ext["problems"], [])

        with self.assertRaises(SecurityError) as exc_ext_aaf:
            export_snapshot(ws, extended(ws / ".aaf" / "snap"), NOW)
        self.assertEqual(exc_ext_aaf.exception.code, "ERR-SNAPSHOT-INSIDE-AAF")

        with self.assertRaises(SecurityError) as exc_ext_nonempty:
            export_snapshot(ws, ext_target, NOW)
        self.assertEqual(exc_ext_nonempty.exception.code, "ERR-SNAPSHOT-NOT-EMPTY")

        # Extended workspace_root input also succeeds cleanly
        ext_ws_out = self.base / "ext-ws-out"
        res_ext_ws = export_snapshot(extended(ws), ext_ws_out, NOW)
        self.assertEqual(res_ext_ws["page_count"], 3)
        self.assertIs(verify_snapshot(ext_ws_out)["valid"], True)

        # 2. >260-char nested destination without \\?\ prefix
        deep_out = self.base / ("d1_" + "a" * 80) / ("d2_" + "b" * 80) / ("d3_" + "c" * 80) / "snap"
        self.assertGreater(len(str(deep_out)), 270)
        deep_res = export_snapshot(ws, deep_out, NOW)
        self.assertEqual(deep_res["page_count"], 3)
        self.assertTrue(extended(deep_out / "index.html").is_file())
        self.assertTrue(extended(deep_out / "pages" / "sub" / "api.md.html").is_file())
        v_deep = verify_snapshot(deep_out)
        self.assertIs(v_deep["valid"], True)
        self.assertEqual(v_deep["problems"], [])

        with self.assertRaises(SecurityError) as exc_deep_ne:
            export_snapshot(ws, deep_out, NOW)
        self.assertEqual(exc_deep_ne.exception.code, "ERR-SNAPSHOT-NOT-EMPTY")

        # Tampering inside a >260-char snapshot is detected cleanly
        deep_page = extended(deep_out / "pages" / "sub" / "api.md.html")
        deep_page.write_bytes(deep_page.read_bytes() + b"<!-- tamper -->")
        v_tamper = verify_snapshot(deep_out)
        self.assertIs(v_tamper["valid"], False)
        self.assertTrue(any("pages/sub/api.md.html" in p for p in v_tamper["problems"]))

        # 3. >260-char workspace root with deep pages exports and verifies cleanly
        deep_ws = self.base / ("w1_" + "x" * 80) / ("w2_" + "y" * 80) / ("w3_" + "z" * 80) / "ws"
        extended(deep_ws / ".aaf").mkdir(parents=True)
        extended(deep_ws / ".aaf" / "pipeline-state.json").write_text(
            json.dumps({"state": "FINALIZED_DONE"}), encoding="utf-8"
        )
        deep_md = deep_ws / "architecture" / "nested" / "deep.md"
        self.assertGreater(len(str(deep_md)), 300)
        extended(deep_md.parent).mkdir(parents=True)
        extended(deep_md).write_text("# Deep page\nhello\n", encoding="utf-8")
        deep_ws_out = self.base / ("o1_" + "m" * 80) / ("o2_" + "n" * 80) / ("o3_" + "p" * 80) / "out"
        self.assertGreater(len(str(deep_ws_out)), 270)
        res_deep_ws = export_snapshot(deep_ws, deep_ws_out, NOW)
        self.assertEqual(res_deep_ws["page_count"], 1)
        v_deep_ws = verify_snapshot(deep_ws_out)
        self.assertIs(v_deep_ws["valid"], True)
        self.assertEqual(v_deep_ws["problems"], [])

    def test_index_and_receipt_redact_quoted_secrets_and_verify_rejects_entity_encoded_secrets(self) -> None:
        ws = self._make_workspace("quoted-secret-ws", with_run_report=False)
        single_state_secret = "api_key = '" + "k" * 40 + "'"
        single_receipt_secret = "token = '" + "m" * 40 + "'"
        (ws / ".aaf" / "pipeline-state.json").write_text(
            json.dumps({"state": single_state_secret}), encoding="utf-8"
        )
        (ws / ".aaf" / "completion-receipt.json").write_text(
            json.dumps({"status": single_receipt_secret, "receipt_id": "rcpt-q1"}), encoding="utf-8"
        )
        out_single = self.base / "snap-single-quoted"
        export_snapshot(ws, out_single, NOW)
        index_single = (out_single / "index.html").read_text(encoding="utf-8")
        receipt_single = (out_single / "receipt-status.json").read_text(encoding="utf-8")
        self.assertNotIn("k" * 40, index_single)
        self.assertNotIn("m" * 40, index_single)
        self.assertNotIn("k" * 40, receipt_single)
        self.assertNotIn("m" * 40, receipt_single)
        self.assertIs(verify_snapshot(out_single)["valid"], True)

        # Double-quoted secrets in state/receipt and quoted token in plan node_count are also redacted
        ws_dbl = self._make_workspace("double-quoted-secret-ws", with_run_report=False)
        (ws_dbl / ".aaf" / "pipeline-state.json").write_text(
            json.dumps({"state": 'api_key = "' + "d" * 40 + '"'}), encoding="utf-8"
        )
        (ws_dbl / ".aaf" / "completion-receipt.json").write_text(
            json.dumps({"status": 'secret = "' + "s" * 40 + '"'}), encoding="utf-8"
        )
        (ws_dbl / ".aaf" / "tree-preview.json").write_text(
            json.dumps({"approved": True, "node_count": "password = '" + "n" * 40 + "'", "nodes": []}),
            encoding="utf-8",
        )
        out_dbl = self.base / "snap-double-quoted"
        export_snapshot(ws_dbl, out_dbl, NOW)
        blob_dbl = "".join(p.read_text(encoding="utf-8") for p in out_dbl.rglob("*") if p.is_file())
        for leaked in ("d" * 40, "s" * 40, "n" * 40):
            self.assertNotIn(leaked, blob_dbl)
        self.assertIs(verify_snapshot(out_dbl)["valid"], True)

        # verify_snapshot rejects HTML-entity-encoded credentials even when snapshot hashes are recomputed
        clean_ws = self._make_workspace("entity-verify-ws", with_run_report=False)
        snap_entity = self.base / "snap-entity-encoded"
        export_snapshot(clean_ws, snap_entity, NOW)
        page_path = snap_entity / "pages" / "overview.md.html"
        page_path.write_text(
            page_path.read_text(encoding="utf-8").replace(
                "</body>",
                "<p>api_key = &#x27;" + "e" * 40 + "&#x27; &amp; secret = &quot;" + "f" * 40 + "&quot;</p></body>",
            ),
            encoding="utf-8",
        )
        _recompute_snapshot_hashes(snap_entity)
        verdict_entity = verify_snapshot(snap_entity)
        self.assertIs(verdict_entity["valid"], False)
        self.assertTrue(any("credential" in p.lower() for p in verdict_entity["problems"]))

        # verify_snapshot also rejects JSON-escaped double-quoted secret in JSON artifact
        snap_json_cred = self.base / "snap-json-escaped-cred"
        export_snapshot(clean_ws, snap_json_cred, NOW)
        r_path = snap_json_cred / "receipt-status.json"
        r_doc = json.loads(r_path.read_text(encoding="utf-8"))
        r_doc["state"] = 'api_key = "' + "g" * 40 + '"'
        r_path.write_text(json.dumps(r_doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        _recompute_snapshot_hashes(snap_json_cred)
        verdict_json = verify_snapshot(snap_json_cred)
        self.assertIs(verdict_json["valid"], False)
        self.assertTrue(any("credential" in p.lower() for p in verdict_json["problems"]))

    def test_verify_rejects_single_quoted_href_and_uppercase_html_network_refs(self) -> None:
        ws = self._make_workspace("html-refs-ws", with_run_report=False)
        # Escaped prose inside Markdown should still pass verify_snapshot
        (ws / "architecture" / "overview.md").write_text(
            "# Overview\nDocs example: <a href=\"https://example.com\">doc</a> and <script>prose</script>.\n",
            encoding="utf-8",
        )
        base_snap = self.base / "snap-prose-ok"
        export_snapshot(ws, base_snap, NOW)
        v_ok = verify_snapshot(base_snap)
        self.assertIs(v_ok["valid"], True, v_ok["problems"])

        # Single-quoted external href -> rejected
        s_sq = self.base / "snap-single-quote-href"
        shutil.copytree(base_snap, s_sq)
        p_sq = s_sq / "pages" / "overview.md.html"
        p_sq.write_text(
            p_sq.read_text(encoding="utf-8").replace("</body>", "<a href='https://evil.example'>x</a></body>"),
            encoding="utf-8",
        )
        _recompute_snapshot_hashes(s_sq)
        v_sq = verify_snapshot(s_sq)
        self.assertIs(v_sq["valid"], False)
        self.assertTrue(any("forbidden html" in p.lower() or "network" in p.lower() for p in v_sq["problems"]))

        # Spaced protocol-relative href -> rejected
        s_pr = self.base / "snap-proto-rel-href"
        shutil.copytree(base_snap, s_pr)
        p_pr = s_pr / "index.html"
        p_pr.write_text(
            p_pr.read_text(encoding="utf-8").replace("</body>", "<a href = //evil.example>x</a></body>"),
            encoding="utf-8",
        )
        _recompute_snapshot_hashes(s_pr)
        v_pr = verify_snapshot(s_pr)
        self.assertIs(v_pr["valid"], False)
        self.assertTrue(any("forbidden html" in p.lower() or "network" in p.lower() for p in v_pr["problems"]))

        # Uppercase .HTML with single-quoted href and .HTM missing NOT_LIVE marker -> both flagged
        s_upper = self.base / "snap-upper-html"
        shutil.copytree(base_snap, s_upper)
        (s_upper / "extra.HTML").write_text(
            '<meta name="aaf-snapshot" content="NOT_LIVE"><p data-aaf-marker="NOT_LIVE">'
            "<a href='http://evil.example'>x</a></p>",
            encoding="utf-8",
        )
        (s_upper / "extra2.HTM").write_text("<p>plain</p>", encoding="utf-8")
        _recompute_snapshot_hashes(s_upper)
        v_upper = verify_snapshot(s_upper)
        self.assertIs(v_upper["valid"], False)
        self.assertTrue(any("extra.HTML" in p and ("forbidden html" in p.lower() or "network" in p.lower()) for p in v_upper["problems"]))
        self.assertTrue(any("extra2.HTM" in p and MARKER in p for p in v_upper["problems"]))


if __name__ == "__main__":
    unittest.main()
