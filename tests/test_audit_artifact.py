"""Unit and packaging-hygiene tests for ``scripts/audit_artifact.py`` (SPEC_12 S12.1 #18, P13-03)."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import shutil
import subprocess
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from typing import Any

from scripts.audit_artifact import audit_archive, main as audit_main
from scripts.build_plugin_bundle import build as build_bundle
from scripts.package_wheel import build as build_wheel

REPO_ROOT = Path(__file__).resolve().parents[1]


def _write_zip(path: Path, entries: tuple[tuple[str, bytes], ...]) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in entries:
            zf.writestr(name, data)
    return path


def _write_tar_gz(path: Path, entries: tuple[tuple[str, bytes], ...]) -> Path:
    with tarfile.open(path, "w:gz") as tf:
        for name, data in entries:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    return path


def _build_dsh_tarball(out_dir: Path) -> Path:
    npm_bin = shutil.which("npm.cmd") or shutil.which("npm")
    assert npm_bin, "npm CLI must be available to pack integrations/dsh"
    proc = subprocess.run(
        [
            npm_bin,
            "pack",
            "./integrations/dsh",
            "--pack-destination",
            str(out_dir),
            "--offline",
            "--ignore-scripts",
            "--no-update-notifier",
            "--no-audit",
            "--no-fund",
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=60,
    )
    assert proc.returncode == 0, f"npm pack failed: {proc.stdout}\n{proc.stderr}"
    tarballs = sorted(out_dir.glob("*.tgz"))
    assert len(tarballs) == 1, f"expected 1 .tgz in {out_dir}, got {tarballs}"
    return tarballs[0]


def _run_cli(argv: list[str]) -> tuple[int, str, str]:
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = audit_main(argv)
    return rc, out.getvalue(), err.getvalue()


class ArtifactAuditTests(unittest.TestCase):
    """P13-03: Console-free, secret-free, cache-free, and fail-closed archive audit."""

    def test_clean_built_wheel_bundle_dsh_tarball_and_sdist_zero_findings(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aaf-p13-03-clean-") as tmp:
            dist_dir = Path(tmp) / "dist"
            dist_dir.mkdir()
            wheel_path = build_wheel(dist_dir)
            bundle_path = build_bundle(dist_dir)
            dsh_tgz = _build_dsh_tarball(dist_dir)
            sdist_path = _write_tar_gz(
                dist_dir / "architect_agent_framework-1.0.0.tar.gz",
                (
                    ("architect_agent_framework-1.0.0/pyproject.toml", b'[project]\nname = "architect-agent-framework"\n'),
                    ("architect_agent_framework-1.0.0/architect_framework/__init__.py", b'"""Pkg."""\n'),
                    ("architect_agent_framework-1.0.0/design/tokens/build-contract.schema.json", b'{"type":"object"}\n'),
                    ("architect_agent_framework-1.0.0/design/tokens/generated/tokens.css", b":root {}\n"),
                    ("architect_agent_framework-1.0.0/.env.example", b"JEV_API_KEY=\n"),
                ),
            )
            self.assertTrue(wheel_path.is_file() and bundle_path.is_file() and dsh_tgz.is_file() and sdist_path.is_file())

            rc_text, stdout_text, stderr_text = _run_cli([str(dist_dir / "*")])
            self.assertEqual(rc_text, 0, f"stdout:\n{stdout_text}\nstderr:\n{stderr_text}")
            self.assertIn("ARTIFACT_AUDIT=PASS", stdout_text)
            self.assertIn("Zero findings.", stdout_text)
            self.assertEqual(stderr_text, "")

            rc_json, stdout_json, _ = _run_cli([str(dist_dir / "*"), "--json"])
            payload: dict[str, Any] = json.loads(stdout_json)
            self.assertEqual(rc_json, 0)
            self.assertTrue(payload["passed"])
            self.assertEqual(payload["violation_count"], 0)
            self.assertEqual(payload["violations"], [])
            self.assertGreater(payload["scanned_files"], 2000)
            self.assertEqual(len(payload["targets"]), 6)

    def test_planted_violations_fail_closed(self) -> None:
        fake_aws = "AKIA" + "X" * 16
        fake_gh = "ghp_" + "a" * 36
        fake_ant = "sk-" + "ant-" + "b" * 24
        fake_pem = "-----BEGIN RSA " + "PRIVATE KEY-----\nMIIEFAKEKEYDATA\n-----END RSA " + "PRIVATE KEY-----\n"
        fake_env_val = "JEV_API_KEY=" + '"' + "z" * 24 + '"\n'
        sentinel_secret = "SUPERSECRETVALUE_" + "9" * 24

        with tempfile.TemporaryDirectory(prefix="aaf-p13-03-neg-") as tmp:
            root = Path(tmp)
            cases: list[tuple[str, tuple[tuple[str, bytes], ...], str]] = [
                ("console-dir.whl", (("architect_framework/console/server.py", b'"""Console."""\n'),), "ARTIFACT-FORBIDDEN-CONSOLE"),
                ("top-console-dir.zip", (("console/server.py", b'"""Console."""\n'),), "ARTIFACT-FORBIDDEN-CONSOLE"),
                ("console-cmd.zip", (("architect_framework/application/console_commands.py", b'"""Cmd."""\n'),), "ARTIFACT-FORBIDDEN-CONSOLE"),
                ("console-att.whl", (("architect_framework/application/console_attested.py", b'"""Att."""\n'),), "ARTIFACT-FORBIDDEN-CONSOLE"),
                ("console-comp.zip", (("architect_framework/interfaces/console_composition.py", b'"""Comp."""\n'),), "ARTIFACT-FORBIDDEN-CONSOLE"),
                ("frozen-console.tar.gz", (("pkg/tests/_frozen_console/test_ui.py", b'"""Frozen."""\n'),), "ARTIFACT-FORBIDDEN-CONSOLE"),
                (
                    "multi-root-console.tar.gz",
                    (
                        ("README.md", b"# readme\n"),
                        ("pkg/architect_framework/console/app.py", b'"""Nested console."""\n'),
                    ),
                    "ARTIFACT-FORBIDDEN-CONSOLE",
                ),
                (
                    "py-console-import.whl",
                    (("architect_framework/leak.py", b"from architect_framework.console.config import resolve_plugin_root\n"),),
                    "ARTIFACT-FORBIDDEN-CONSOLE",
                ),
                (
                    "py-frozen-import.zip",
                    (("architect_framework/leak.py", b"import tests._frozen_console.support\n"),),
                    "ARTIFACT-FORBIDDEN-CONSOLE",
                ),
                (
                    "dsh-console-ref.tgz",
                    (
                        ("package/package.json", b'{"name":"aaf-architect-dsh"}\n'),
                        ("package/lib/index.js", b'const route = "/api/document-tree";\n'),
                    ),
                    "ARTIFACT-FORBIDDEN-CONSOLE",
                ),
                (
                    "hooks-console-ref.zip",
                    (("hooks/hooks.json", b'{"cmd": "architect_framework.application.console_commands"}\n'),),
                    "ARTIFACT-FORBIDDEN-CONSOLE",
                ),
                ("aaf-dir.whl", ((".aaf/pipeline-state.json", b"{}\n"),), "ARTIFACT-FORBIDDEN-AAF"),
                ("dsh-aaf.tgz", (("package/.aaf/state.json", b"{}\n"),), "ARTIFACT-FORBIDDEN-AAF"),
                ("aaf-legacy.zip", (("sub/.aaf-legacy-v4/old.json", b"{}\n"),), "ARTIFACT-FORBIDDEN-AAF"),
                ("env-root.zip", ((".env", sentinel_secret.encode("utf-8")),), "ARTIFACT-FORBIDDEN-SECRET"),
                ("env-local.tgz", (("package/.env.local", sentinel_secret.encode("utf-8")),), "ARTIFACT-FORBIDDEN-SECRET"),
                ("env-upper.whl", ((".ENV", b"KEY=1\n"),), "ARTIFACT-FORBIDDEN-SECRET"),
                ("tls-key.zip", (("certs/server.key", sentinel_secret.encode("utf-8")),), "ARTIFACT-FORBIDDEN-SECRET"),
                ("tls-pem.tgz", (("package/CERT.PEM", sentinel_secret.encode("utf-8")),), "ARTIFACT-FORBIDDEN-SECRET"),
                ("ssh-key.whl", (("keys/id_rsa", sentinel_secret.encode("utf-8")),), "ARTIFACT-FORBIDDEN-SECRET"),
                ("ssh-ed.zip", (("keys/id_ed25519", b"ssh\n"),), "ARTIFACT-FORBIDDEN-SECRET"),
                ("secrets-json.whl", (("secrets.json", b'{"k":"v"}\n'),), "ARTIFACT-FORBIDDEN-SECRET"),
                ("p12-cert.zip", (("certs/prod.p12", b"binary\n"),), "ARTIFACT-FORBIDDEN-SECRET"),
                ("creds-file.tgz", (("package/prod_credentials.json", b"{}\n"),), "ARTIFACT-FORBIDDEN-SECRET"),
                ("tokens-json.zip", (("package/tokens.json", b'{"t":"secret"}\n'),), "ARTIFACT-FORBIDDEN-SECRET"),
                ("tokens-bare.whl", (("package/tokens", b"secret\n"),), "ARTIFACT-FORBIDDEN-SECRET"),
                ("dot-tokens-dir.tgz", (("package/.tokens/auth.txt", b"secret\n"),), "ARTIFACT-FORBIDDEN-SECRET"),
                ("token-store-dir.zip", (("package/token_store/oauth.txt", b"secret\n"),), "ARTIFACT-FORBIDDEN-SECRET"),
                ("design-tokens-secret.zip", (("design" + "/tokens/tokens.json", b'{"t":"secret"}\n'),), "ARTIFACT-FORBIDDEN-SECRET"),
                ("content-pem.whl", (("architect_framework/leaked.py", f'KEY = """\n{fake_pem}"""\n'.encode("utf-8")),), "ARTIFACT-FORBIDDEN-SECRET"),
                ("content-pem-txt.zip", (("contracts/cert.txt", fake_pem.encode("utf-8")),), "ARTIFACT-FORBIDDEN-SECRET"),
                ("content-aws.zip", (("contracts/note.txt", f"aws={fake_aws}\n".encode("utf-8")),), "ARTIFACT-FORBIDDEN-SECRET"),
                ("content-gh.tgz", (("package/lib/index.js", f'const t = "{fake_gh}";\n'.encode("utf-8")),), "ARTIFACT-FORBIDDEN-SECRET"),
                ("content-ant.zip", (("README.md", f"token {fake_ant}\n".encode("utf-8")),), "ARTIFACT-FORBIDDEN-SECRET"),
                ("content-jev.whl", (("architect_framework/cfg.py", fake_env_val.encode("utf-8")),), "ARTIFACT-FORBIDDEN-SECRET"),
                ("pycache.whl", (("architect_framework/__pycache__/x.cpython-312.pyc", b"\x00\x00"),), "ARTIFACT-FORBIDDEN-CACHE"),
                ("pyc-upper.zip", (("architect_framework/mod.PYC", b"\x00\x00"),), "ARTIFACT-FORBIDDEN-CACHE"),
                ("pyo.whl", (("architect_framework/mod.pyo", b"\x00\x00"),), "ARTIFACT-FORBIDDEN-CACHE"),
                ("pytest-cache.zip", ((".pytest_cache/v/cache/lastfailed", b"{}\n"),), "ARTIFACT-FORBIDDEN-CACHE"),
                ("mypy-cache.tar.gz", (("pkg/.mypy_cache/3.12/meta.json", b"{}\n"),), "ARTIFACT-FORBIDDEN-CACHE"),
                ("ruff-cache.zip", ((".ruff_cache/0.14/x", b"1\n"),), "ARTIFACT-FORBIDDEN-CACHE"),
                ("git-dir.tgz", (("package/.git/HEAD", b"ref: refs/heads/main\n"),), "ARTIFACT-FORBIDDEN-CACHE"),
                ("node-modules.tgz", (("package/node_modules/dep/index.js", b"export {};\n"),), "ARTIFACT-FORBIDDEN-NODE-MODULES"),
                ("node-modules.zip", (("node_modules/pkg/index.js", b"module.exports = {};\n"),), "ARTIFACT-FORBIDDEN-NODE-MODULES"),
            ]
            for filename, entries, expected_code in cases:
                with self.subTest(case=filename):
                    archive_path = root / filename
                    if filename.endswith((".whl", ".zip")):
                        _write_zip(archive_path, entries)
                    else:
                        _write_tar_gz(archive_path, entries)
                    report = audit_archive(archive_path)
                    self.assertFalse(report["passed"], f"{filename} unexpectedly passed")
                    codes = {f.code for f in report["findings"]}
                    self.assertIn(expected_code, codes, f"{filename}: got codes {codes}")
                    rendered = "\n".join(report["violations"])
                    self.assertNotIn(sentinel_secret, rendered)
                    self.assertNotIn(fake_aws, rendered)
                    self.assertNotIn(fake_gh, rendered)
                    self.assertNotIn(fake_ant, rendered)

            # Tarball symlink and traversal entries must fail closed too.
            sym_tar = root / "symlink-escape.tgz"
            with tarfile.open(sym_tar, "w:gz") as tf:
                sym = tarfile.TarInfo("package/link")
                sym.type = tarfile.SYMTYPE
                sym.linkname = "/etc/passwd"
                tf.addfile(sym)
            sym_report = audit_archive(sym_tar)
            self.assertFalse(sym_report["passed"])
            self.assertIn("ARTIFACT-FORBIDDEN-SYMLINK", {f.code for f in sym_report["findings"]})

            trav_tar = root / "traversal.tar.gz"
            _write_tar_gz(trav_tar, (("../outside.txt", b"hi\n"),))
            trav_report = audit_archive(trav_tar)
            self.assertFalse(trav_report["passed"])
            self.assertIn("ARTIFACT-UNSAFE-MEMBER-PATH", {f.code for f in trav_report["findings"]})

    def test_missing_empty_corrupt_and_sidecar_targets_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aaf-p13-03-targets-") as tmp:
            root = Path(tmp)

            # Unmatched glob / missing dir
            rc_missing, _, _ = _run_cli([str(root / "no_such_dist" / "*"), "--json"])
            self.assertEqual(rc_missing, 1)

            # Existing but empty directory glob
            empty_dir = root / "empty_dist"
            empty_dir.mkdir()
            rc_empty_glob, out_empty_glob, _ = _run_cli([str(empty_dir / "*"), "--json"])
            self.assertEqual(rc_empty_glob, 1)
            self.assertIn("AUDIT-MISSING-TARGET", json.dumps(json.loads(out_empty_glob)["violations"]))

            # Blank target string
            rc_blank, _, _ = _run_cli([""])
            self.assertEqual(rc_blank, 1)

            # Empty archives
            for name in ("empty.whl", "empty.zip", "empty.tgz"):
                p = root / name
                if name.endswith(".tgz"):
                    _write_tar_gz(p, ())
                else:
                    _write_zip(p, ())
                rep = audit_archive(p)
                self.assertFalse(rep["passed"], name)
                self.assertEqual({f.code for f in rep["findings"]}, {"AUDIT-EMPTY-ARCHIVE"})

            # Corrupt and unsupported files
            bad_whl = root / "corrupt.whl"
            bad_whl.write_bytes(b"not a zip")
            self.assertEqual({f.code for f in audit_archive(bad_whl)["findings"]}, {"AUDIT-ARCHIVE-ERROR"})
            txt_file = root / "notes.txt"
            txt_file.write_text("plain text\n", encoding="utf-8")
            self.assertEqual({f.code for f in audit_archive(txt_file)["findings"]}, {"AUDIT-ARCHIVE-ERROR"})

            # Orphan sidecar alone must fail closed
            orphan_sha = root / "missing.whl.sha256"
            orphan_sha.write_text("0" * 64 + "  missing.whl\n", encoding="utf-8")
            rc_orphan, out_orphan, _ = _run_cli([str(orphan_sha), "--json"])
            self.assertEqual(rc_orphan, 1)
            self.assertFalse(json.loads(out_orphan)["passed"])

            # Tampered sidecar next to a clean wheel must fail closed
            clean_whl = _write_zip(root / "clean-1.0.0-py3-none-any.whl", (("architect_framework/__init__.py", b'"""Ok."""\n'),))
            good_digest = hashlib.sha256(clean_whl.read_bytes()).hexdigest()
            sidecar = root / "clean-1.0.0-py3-none-any.whl.sha256"
            sidecar.write_text(f"{good_digest}  {clean_whl.name}\n", encoding="utf-8")
            rc_ok, _, _ = _run_cli([str(clean_whl), str(sidecar), "--json"])
            self.assertEqual(rc_ok, 0)

            sidecar.write_text("f" * 64 + f"  {clean_whl.name}\n", encoding="utf-8")
            rc_tampered, out_tampered, _ = _run_cli([str(clean_whl), str(sidecar), "--json"])
            self.assertEqual(rc_tampered, 1)
            self.assertIn("ARTIFACT-SIDECAR-INVALID", json.dumps(json.loads(out_tampered)["violations"]))


if __name__ == "__main__":
    unittest.main()
