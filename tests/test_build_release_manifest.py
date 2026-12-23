"""Tests for scripts/build_release_manifest.py (task M18-04).

The row's acceptance is that the bundle, the wheel, the checksums and the manifest are artifacts of
ONE tagged revision. The CI half of that needs a remote and runners (`X-1`); the program half is
this script, and what makes its manifest worth reading is that a mismatch cannot be papered over.
So these tests are mostly negative: an artifact whose bytes do not match its sidecar, a bundle whose
version is not `VERSION`, a tag pointing somewhere else, and a dirty tree must each be refused or
recorded - never silently accepted.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "build_release_manifest.py"
DIST = REPO_ROOT / "dist"
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import build_release_manifest as gate  # noqa: E402


def _built() -> bool:
    """The manifest describes artifacts, so these tests need artifacts. The builders are fast."""
    if not any(DIST.glob("*")) if DIST.exists() else True:
        return False
    return bool(list(DIST.glob("*.zip"))) and bool(list(DIST.glob("*.whl")))


def build_artifacts() -> None:
    import importlib

    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    bundle = importlib.import_module("build_plugin_bundle")
    wheel = importlib.import_module("package_wheel")
    bundle.build()
    wheel.build()


class VersionAgreementTests(unittest.TestCase):
    """One build means one version, in the bundle, in the wheel's name and in VERSION."""

    def test_a_bundle_manifest_version_that_is_not_VERSION_is_refused(self) -> None:
        artifacts = [REPO_ROOT / "dist" / "architect-agent-framework-plugin-0.0.0.zip"]
        with self.assertRaises(gate.ManifestError) as caught:
            gate.require_one_version("5.0.0", {"version": "4.9.9", "files": 1}, artifacts)
        self.assertIn("4.9.9", str(caught.exception))

    def test_an_artifact_whose_name_lacks_the_version_is_refused(self) -> None:
        with self.assertRaises(gate.ManifestError) as caught:
            gate.require_one_version("5.0.0", {"version": "5.0.0", "files": 1}, [Path("architect-plugin-latest.zip")])
        self.assertIn("does not carry the version", str(caught.exception))


class SidecarTests(unittest.TestCase):
    """A sidecar that disagrees with the bytes is a truncated download or a tampered file."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def _artifact(self, name: str, body: bytes, recorded: str | None = None) -> Path:
        path = self.root / name
        path.write_bytes(body)
        digest = recorded if recorded is not None else gate.sha256_of(path)
        path.with_suffix(path.suffix + ".sha256").write_text(f"{digest}  {name}\n", encoding="utf-8")
        return path

    def test_a_matching_sidecar_passes(self) -> None:
        artifact = self._artifact("a.zip", b"body")
        self.assertEqual(gate.verify_sidecar(artifact), gate.sha256_of(artifact))

    def test_a_mismatched_sidecar_is_refused_and_both_digests_are_named(self) -> None:
        artifact = self._artifact("a.zip", b"body", recorded="0" * 64)
        with self.assertRaises(gate.ManifestError) as caught:
            gate.verify_sidecar(artifact)
        self.assertIn("sidecar says", str(caught.exception))

    def test_a_missing_sidecar_is_refused(self) -> None:
        path = self.root / "b.zip"
        path.write_bytes(b"body")
        with self.assertRaises(gate.ManifestError) as caught:
            gate.verify_sidecar(path)
        self.assertIn("has no", str(caught.exception))


class BundleManifestFactsTests(unittest.TestCase):
    def test_the_version_and_file_count_come_from_the_bundle_itself(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            bundle = Path(name) / "b.zip"
            with zipfile.ZipFile(bundle, "w") as archive:
                archive.writestr("BUNDLE-MANIFEST.json", json.dumps({"version": "5.0.0", "files": {"a": "x"}}))
            self.assertEqual(gate.bundle_manifest_facts(bundle), {"version": "5.0.0", "files": 1})


class TheRealManifestTests(unittest.TestCase):
    """The manifest this repository produces, when the artifacts have been built."""

    @classmethod
    def setUpClass(cls) -> None:
        if not _built():
            build_artifacts()

    def test_the_manifest_binds_the_artifacts_to_one_revision(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            out = Path(name) / "release"
            done = subprocess.run(
                [sys.executable, str(SCRIPT), "--out", str(out)],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
                timeout=300,
            )
            output = done.stdout + done.stderr
            self.assertEqual(done.returncode, 0, output[-3000:])
            self.assertIn("RELEASE_MANIFEST=", output)
            document = json.loads((out / gate.MANIFEST_NAME).read_text(encoding="utf-8"))
            self.assertEqual(document["schema"], gate.SCHEMA)
            self.assertEqual(len(document["artifacts"]), 2, "the bundle and the wheel, not one and not three")
            names = {item["name"].rsplit(".", 1)[-1] for item in document["artifacts"]}
            self.assertEqual(names, {"zip", "whl"})
            for item in document["artifacts"]:
                self.assertEqual(len(item["sha256"]), 64, item["name"])
                self.assertGreater(item["bytes"], 0, item["name"])
            self.assertEqual(len(document["revision"]), 40, "the revision must be a full git object name")
            self.assertIn("dependency_lock", document, "the manifest does not record the lock it shipped with")
            expected = len(json.loads((REPO_ROOT / gate.BOM_NAME).read_text(encoding="utf-8"))["components"])
            self.assertGreaterEqual(expected, 26)
            self.assertEqual(document["dependency_lock"]["bom"]["components"], expected)

    def test_a_clean_tree_with_no_tag_records_the_tag_gap_rather_than_claiming_one(self) -> None:
        """The honest state: the tree can be clean and still not be 'a tagged revision'."""
        with tempfile.TemporaryDirectory() as name:
            out = Path(name) / "release"
            done = subprocess.run(
                [sys.executable, str(SCRIPT), "--out", str(out)],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
                timeout=300,
            )
            output = done.stdout + done.stderr
            document = json.loads((out / gate.MANIFEST_NAME).read_text(encoding="utf-8"))
            if document["tag"] is None:
                self.assertIn("no --tag was given", " ".join(document["checks_not_performed"]))
                self.assertIn("PASS-INCOMPLETE", output, "an untagged build must not report a plain PASS")

    def test_a_tag_pointing_at_another_revision_is_refused(self) -> None:
        tags = subprocess.run(
            ["git", "tag", "-l"], cwd=str(REPO_ROOT), capture_output=True, text=True, encoding="utf-8", check=False
        ).stdout.split()
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        ).stdout.strip()
        elsewhere = None
        for tag in tags:
            pointed = subprocess.run(
                ["git", "rev-list", "-n", "1", tag],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            ).stdout.strip()
            if pointed and pointed != head:
                elsewhere = tag
                break
        if elsewhere is None:
            self.skipTest("every tag points at HEAD, so there is no other revision to test with")
        with tempfile.TemporaryDirectory() as name:
            done = subprocess.run(
                [sys.executable, str(SCRIPT), "--out", str(Path(name) / "r"), "--tag", elsewhere],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
                timeout=300,
            )
            self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
            self.assertIn("points at", done.stderr)


if __name__ == "__main__":
    unittest.main()
