from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import build_plugin_bundle  # noqa: E402
import package_wheel  # noqa: E402


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _npm_command() -> str:
    found = shutil.which("npm.cmd") if os.name == "nt" else shutil.which("npm")
    return found or shutil.which("npm") or "npm"


class TestCleanWheelInstall(unittest.TestCase):
    def test_wheel_installs_outside_source_without_console(self) -> None:
        script_path = ROOT / "scripts" / "check_wheel_install.py"
        self.assertNotIn("/api/document-tree", script_path.read_text(encoding="utf-8"))
        result = subprocess.run(
            [sys.executable, str(script_path)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        pass_lines = [line for line in result.stdout.splitlines() if line.startswith("CLEAN_WHEEL_INSTALL=PASS ")]
        self.assertEqual(len(pass_lines), 1, result.stdout)
        payload = json.loads(pass_lines[0].split("CLEAN_WHEEL_INSTALL=PASS ", 1)[1])
        self.assertEqual(payload["package_smoke"], "PASS")
        self.assertFalse(payload["console_imported"])
        self.assertEqual(payload["contracts_preflight"], "PASS")
        self.assertEqual(payload["exported_skills_discovery"]["rejected"], 0)
        self.assertGreater(payload["skill_frames"], 0)


class TestReproduciblePackageAndBundle(unittest.TestCase):
    def test_source_date_epoch_validation_and_default_stamp(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SOURCE_DATE_EPOCH", None)
            self.assertEqual(package_wheel.zip_stamp(), (2026, 1, 1, 0, 0, 0))
        with mock.patch.dict(os.environ, {"SOURCE_DATE_EPOCH": "1700000000"}):
            self.assertEqual(package_wheel.zip_stamp(), (2023, 11, 14, 22, 13, 20))
        with mock.patch.dict(os.environ, {"SOURCE_DATE_EPOCH": "not-an-int"}):
            with self.assertRaises(ValueError):
                package_wheel.zip_stamp()
        with mock.patch.dict(os.environ, {"SOURCE_DATE_EPOCH": "100"}):
            with self.assertRaises(ValueError):
                package_wheel.zip_stamp()

    def test_two_builds_of_wheel_and_bundle_have_identical_hashes_and_honor_source_date_epoch(self) -> None:
        expected_stamp = (2023, 11, 14, 22, 13, 20)
        with tempfile.TemporaryDirectory(prefix="aaf-repro-pkg-") as tmp_dir:
            tmp = Path(tmp_dir)
            with mock.patch.dict(os.environ, {"SOURCE_DATE_EPOCH": "1700000000"}):
                wheel_1 = package_wheel.build(tmp / "wheel-1")
                wheel_2 = package_wheel.build(tmp / "wheel-2")
                bundle_1 = build_plugin_bundle.build(tmp / "bundle-1")
                bundle_2 = build_plugin_bundle.build(tmp / "bundle-2")

            self.assertEqual(_sha256_file(wheel_1), _sha256_file(wheel_2))
            self.assertEqual(_sha256_file(bundle_1), _sha256_file(bundle_2))

            with zipfile.ZipFile(wheel_1) as whl:
                self.assertTrue(all(info.date_time == expected_stamp for info in whl.infolist()))
                whl_names = set(whl.namelist())
            with zipfile.ZipFile(bundle_1) as bnd:
                self.assertTrue(all(info.date_time == expected_stamp for info in bnd.infolist()))
                bnd_names = set(bnd.namelist())
                manifest = json.loads(bnd.read(build_plugin_bundle.MANIFEST_NAME).decode("utf-8"))

            for names in (whl_names, bnd_names):
                self.assertFalse(any(n.startswith("architect_framework/console/") for n in names))
                self.assertFalse(
                    any(
                        n.endswith(("console_attested.py", "console_commands.py", "console_composition.py"))
                        for n in names
                    )
                )

            discovery = manifest["exported_skills_discovery"]
            self.assertEqual(discovery["rejected"], 0)
            self.assertGreater(discovery["domain"], 0)
            self.assertGreater(discovery["task"], 0)

            shared_digests = manifest["shared_content_digests"]
            expected_shared = sorted(n for n in bnd_names if n.startswith("exported_skills/_shared/"))
            self.assertTrue(expected_shared)
            self.assertEqual(sorted(shared_digests), expected_shared)
            for rel, digest in shared_digests.items():
                self.assertEqual(digest, manifest["files"][rel], rel)

    def test_exported_skills_discovery_and_console_exclusion_fail_closed(self) -> None:
        self.assertIsNotNone(package_wheel._forbidden_reason("architect_framework/console/server.py"))
        self.assertIsNotNone(package_wheel._forbidden_reason("architect_framework/application/console_commands.py"))
        self.assertIsNotNone(build_plugin_bundle._forbidden("architect_framework/console/server.py"))
        with self.assertRaises(ValueError):
            package_wheel._assert_packaged_surface(
                {"architect_framework/console/server.py": b"x"}, ["architect_framework"]
            )

        with tempfile.TemporaryDirectory(prefix="aaf-bad-skills-") as tmp_dir:
            fake_root = Path(tmp_dir)
            shutil.copytree(ROOT / "contracts", fake_root / "contracts")
            bad_leaf = fake_root / "exported_skills" / "domains" / "01_broken" / "bad-leaf"
            bad_leaf.mkdir(parents=True)
            (bad_leaf / "skill-contract.yml").write_text("not_valid: true\n", encoding="utf-8")
            shared_dir = fake_root / "exported_skills" / "_shared"
            shared_dir.mkdir(parents=True)
            (shared_dir / "note.md").write_text("# shared\n", encoding="utf-8")
            with self.assertRaises(ValueError) as caught:
                package_wheel.verify_exported_skills_discovery(
                    {"exported_skills/_shared/note.md": b"# shared\n"}, repo_root=fake_root
                )
            self.assertIn("rejected", str(caught.exception))

    def test_dsh_cordis_bundle_npm_pack_is_reproducible_and_matches_checked_in_lib(self) -> None:
        dsh_dir = ROOT / "integrations" / "dsh"
        check = subprocess.run(
            ["node", "scripts/build.mjs", "--check"],
            cwd=dsh_dir,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)

        npm_bin = _npm_command()
        with tempfile.TemporaryDirectory(prefix="aaf-dsh-pack-") as tmp_dir:
            tmp = Path(tmp_dir)
            dir_1 = tmp / "pack-1"
            dir_2 = tmp / "pack-2"
            dir_1.mkdir()
            dir_2.mkdir()
            pack_1 = subprocess.run(
                [npm_bin, "pack", "--pack-destination", str(dir_1)],
                cwd=dsh_dir,
                capture_output=True,
                text=True,
                check=False,
                timeout=60,
            )
            self.assertEqual(pack_1.returncode, 0, pack_1.stdout + pack_1.stderr)
            pack_2 = subprocess.run(
                [npm_bin, "pack", "--pack-destination", str(dir_2)],
                cwd=dsh_dir,
                capture_output=True,
                text=True,
                check=False,
                timeout=60,
            )
            self.assertEqual(pack_2.returncode, 0, pack_2.stdout + pack_2.stderr)

            tgz_1 = sorted(dir_1.glob("*.tgz"))
            tgz_2 = sorted(dir_2.glob("*.tgz"))
            self.assertEqual(len(tgz_1), 1)
            self.assertEqual(len(tgz_2), 1)
            self.assertEqual(_sha256_file(tgz_1[0]), _sha256_file(tgz_2[0]))

            with tarfile.open(tgz_1[0], "r:gz") as tar:
                names = {m.name for m in tar.getmembers() if m.isfile()}
                self.assertEqual(names, {"package/package.json", "package/cordis.patch.yml", "package/lib/index.js"})
                extracted = tar.extractfile("package/lib/index.js")
                assert extracted is not None
                self.assertEqual(extracted.read(), (dsh_dir / "lib" / "index.js").read_bytes())


if __name__ == "__main__":
    unittest.main()
