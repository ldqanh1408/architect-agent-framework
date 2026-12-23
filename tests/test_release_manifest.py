"""Unit and integration tests for CycloneDX SBOM, provenance, and `--verify` (P13-04, S12.1 #18)."""

from __future__ import annotations

import hashlib
import importlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_release_manifest as gate  # noqa: E402
import pin_dependencies as lock_gate  # noqa: E402

SCRIPT = SCRIPTS_DIR / "build_release_manifest.py"


def _copy_dir(src: Path, dst: Path) -> Path:
    shutil.copytree(src, dst)
    return dst


def _init_temp_git_repo(root: Path, *, with_tag: str | None = None) -> tuple[Path, str]:
    """Create a minimal self-contained git repo with pyproject, lock, VERSION, and built dist artifacts."""
    root.mkdir(parents=True, exist_ok=True)
    version = "1.2.3"
    product = "sample-pkg"
    (root / "VERSION").write_bytes(f"{version}\n".encode("utf-8"))
    (root / "pyproject.toml").write_bytes(
        (
            "[project]\n"
            f'name = "{product}"\n'
            f'version = "{version}"\n'
            'license = { text = "MIT" }\n'
            "dependencies = [\n"
            '    "alpha>=1.0",\n'
            '    "beta_lib==2.0.0",\n'
            "]\n"
        ).encode("utf-8")
    )
    h_alpha = "a" * 64
    h_beta = "b" * 64
    h_gamma = "c" * 64
    (root / "requirements.lock.txt").write_bytes(
        (
            f"alpha==1.4.0 \\\n    --hash=sha256:{h_alpha}\n"
            f"beta-lib==2.0.0 \\\n    --hash=sha256:{h_beta}\n"
            f"gamma==0.9.1 \\\n    --hash=sha256:{h_gamma}\n"
        ).encode("utf-8")
    )
    (root / "BOM.json").write_bytes(
        json.dumps(
            {
                "schema": "aaf-bill-of-materials/v1",
                "components": [
                    {"name": "alpha", "version": "1.4.0", "license": "MIT", "sha256": [h_alpha]},
                    {"name": "beta-lib", "version": "2.0.0", "license": "Apache-2.0", "sha256": [h_beta]},
                    {"name": "gamma", "version": "0.9.1", "license": "BSD-3-Clause", "sha256": [h_gamma]},
                ],
            },
            indent=2,
            sort_keys=True,
        ).encode("utf-8")
        + b"\n"
    )
    dist = root / "dist"
    dist.mkdir()
    bundle = dist / f"{product}-plugin-{version}.zip"
    with zipfile.ZipFile(bundle, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("BUNDLE-MANIFEST.json", json.dumps({"version": version, "files": {"x.txt": "0" * 64}}))
        zf.writestr("x.txt", "hello")
    wheel = dist / f"sample_pkg-{version}-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"sample_pkg-{version}.dist-info/METADATA", f"Name: {product}\nVersion: {version}\n")
    for art in (bundle, wheel):
        digest = hashlib.sha256(art.read_bytes()).hexdigest()
        art.with_suffix(art.suffix + ".sha256").write_bytes(f"{digest}  {art.name}\n".encode("utf-8"))

    for args in (
        ["init"],
        ["config", "user.email", "test@example.invalid"],
        ["config", "user.name", "Test Builder"],
        ["add", "VERSION", "pyproject.toml", "requirements.lock.txt", "BOM.json"],
        ["commit", "-m", "initial commit"],
    ):
        proc = subprocess.run(["git", *args], cwd=str(root), capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise AssertionError(f"git {args} failed: {proc.stderr}")
    if with_tag:
        proc = subprocess.run(["git", "tag", with_tag], cwd=str(root), capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise AssertionError(f"git tag failed: {proc.stderr}")
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=str(root), capture_output=True, text=True, check=True
    ).stdout.strip()
    return dist, head


class ReleaseManifestSbomTests(unittest.TestCase):
    """AC1: CycloneDX SBOM lists every runtime dependency dynamically + artifact hashes."""

    _tmp_root: tempfile.TemporaryDirectory[str]
    _built_dist: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp_root = tempfile.TemporaryDirectory()
        cls._built_dist = Path(cls._tmp_root.name) / "dist"
        bundle = importlib.import_module("build_plugin_bundle")
        wheel = importlib.import_module("package_wheel")
        bundle.build(cls._built_dist)
        wheel.build(cls._built_dist)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp_root.cleanup()

    def test_sbom_lists_every_runtime_dependency_and_artifact_hashes(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            dist_dir = _copy_dir(self._built_dist, Path(tmpdir) / "dist")
            proc = subprocess.run(
                [sys.executable, str(SCRIPT), "--dist-dir", str(dist_dir)],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
                timeout=120,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            sboms = sorted(dist_dir.glob("*.sbom.json"))
            self.assertEqual(len(sboms), 1, f"expected one *.sbom.json in {dist_dir}, found {sboms}")
            sbom_bytes = sboms[0].read_bytes()
            self.assertNotIn(b"\r\n", sbom_bytes, "SBOM must use LF line endings")
            sbom = json.loads(sbom_bytes.decode("utf-8"))

            self.assertEqual(sbom.get("bomFormat"), "CycloneDX")
            self.assertEqual(sbom.get("specVersion"), "1.5")
            version = (REPO_ROOT / "VERSION").read_text(encoding="utf-8").strip()
            pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
            self.assertEqual(sbom["metadata"]["component"]["name"], pyproject["name"])
            self.assertEqual(sbom["metadata"]["component"]["version"], version)

            pins = lock_gate.parse_lock((REPO_ROOT / "requirements.lock.txt").read_text(encoding="utf-8"))
            expected_deps = {
                (name, entry["version"])
                for name, record in pins.items()
                for entry in record["entries"]
            }
            direct_names = {
                lock_gate._normalise(re.split(r"[<>=!~\[; ]", spec, maxsplit=1)[0])
                for spec in pyproject["dependencies"]
            }
            self.assertTrue(direct_names <= set(pins), "direct pyproject deps must be covered by lock")

            lib_components = [c for c in sbom.get("components", []) if c.get("type") == "library"]
            actual_deps = {(c.get("name"), c.get("version")): c for c in lib_components}
            self.assertEqual(set(actual_deps), expected_deps)
            for (dep_name, dep_ver), comp in actual_deps.items():
                self.assertEqual(comp.get("purl"), f"pkg:pypi/{dep_name}@{dep_ver}")
                self.assertTrue(comp.get("hashes"), f"{dep_name} missing sha256 hashes")
                self.assertTrue(comp.get("licenses"), f"{dep_name} missing license metadata")

            artifact_components = {
                c["name"]: c for c in sbom.get("components", []) if c.get("type") == "file"
            }
            built_files = sorted(p for p in dist_dir.iterdir() if p.suffix in {".zip", ".whl"})
            self.assertEqual(set(artifact_components), {p.name for p in built_files})
            for artifact in built_files:
                digests = {h["alg"]: h["content"] for h in artifact_components[artifact.name]["hashes"]}
                self.assertEqual(digests.get("SHA-256"), gate.sha256_of(artifact))

            verify_proc = subprocess.run(
                [sys.executable, str(SCRIPT), "--verify", "--dist-dir", str(dist_dir)],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
                timeout=120,
            )
            self.assertEqual(verify_proc.returncode, 0, verify_proc.stdout + verify_proc.stderr)
            self.assertIn("RELEASE_VERIFY=PASS", verify_proc.stdout)

    def test_verify_fails_when_runtime_dependency_missing_from_sbom(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            repo = Path(tmpdir) / "repo"
            dist, _head = _init_temp_git_repo(repo)
            self.assertEqual(gate.build(dist, None, dist_dir=dist, repo_root=repo), 0)
            sbom_path = next(dist.glob("*.sbom.json"))
            sbom = json.loads(sbom_path.read_text(encoding="utf-8"))
            # Drop one runtime library component (without touching artifact hashes) and re-sync provenance subject sha256
            sbom["components"] = [
                c for c in sbom["components"] if not (c.get("type") == "library" and c.get("name") == "gamma")
            ]
            gate.write_json_lf(sbom_path, sbom)
            prov_path = next(dist.glob("*.provenance.json"))
            prov = json.loads(prov_path.read_text(encoding="utf-8"))
            new_sbom_sha = gate.sha256_of(sbom_path)
            for subj in prov["subject"]:
                if subj["name"] == sbom_path.name:
                    subj["digest"]["sha256"] = new_sbom_sha
            gate.write_json_lf(prov_path, prov)
            manifest_path = dist / gate.MANIFEST_NAME
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["sbom"]["sha256"] = new_sbom_sha
            manifest["provenance"]["sha256"] = gate.sha256_of(prov_path)
            gate.write_json_lf(manifest_path, manifest)

            self.assertEqual(gate.verify(dist, dist, None, repo_root=repo), 1)

    def test_build_refuses_when_direct_dependency_missing_from_lock(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            repo = Path(tmpdir) / "repo"
            dist, _head = _init_temp_git_repo(repo)
            pyproject_path = repo / "pyproject.toml"
            pyproject_path.write_text(
                pyproject_path.read_text(encoding="utf-8").replace('"beta_lib==2.0.0",', '"beta_lib==2.0.0",\n    "unpinned-missing>=1.0",'),
                encoding="utf-8",
            )
            with self.assertRaises(gate.ManifestError) as caught:
                gate.runtime_dependencies(repo)
            self.assertIn("unpinned-missing", str(caught.exception))
            self.assertEqual(gate.build(dist, None, dist_dir=dist, repo_root=repo), 1)


class ReleaseManifestVerifyTests(unittest.TestCase):
    """AC2: Provenance statement binds artifact hashes, SBOM hash, and git revision and verifies."""

    def test_provenance_verifies_for_built_artifacts_and_is_deterministic(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            repo = Path(tmpdir) / "repo"
            dist, head = _init_temp_git_repo(repo, with_tag="v1.2.3")
            out_a = Path(tmpdir) / "out-a"
            out_b = Path(tmpdir) / "out-b"
            self.assertEqual(gate.build(out_a, "v1.2.3", dist_dir=dist, repo_root=repo), 0)
            self.assertEqual(gate.build(out_b, "v1.2.3", dist_dir=dist, repo_root=repo), 0)

            sbom_a = next(out_a.glob("*.sbom.json"))
            sbom_b = next(out_b.glob("*.sbom.json"))
            prov_a = next(out_a.glob("*.provenance.json"))
            prov_b = next(out_b.glob("*.provenance.json"))
            self.assertEqual(sbom_a.read_bytes(), sbom_b.read_bytes(), "SBOM build must be deterministic")
            self.assertEqual(prov_a.read_bytes(), prov_b.read_bytes(), "provenance build must be deterministic")

            prov = json.loads(prov_a.read_text(encoding="utf-8"))
            self.assertEqual(prov.get("_type"), "https://in-toto.io/Statement/v1")
            self.assertEqual(prov.get("predicateType"), "https://slsa.dev/provenance/v1")
            subjects = {s["name"]: s["digest"]["sha256"] for s in prov["subject"]}
            self.assertEqual(subjects[sbom_a.name], gate.sha256_of(sbom_a))
            for art in dist.iterdir():
                if art.suffix in {".zip", ".whl"}:
                    self.assertEqual(subjects[art.name], gate.sha256_of(art))
            resolved = prov["predicate"]["buildDefinition"]["resolvedDependencies"]
            commits = [entry.get("digest", {}).get("gitCommit") for entry in resolved if "gitCommit" in entry.get("digest", {})]
            self.assertEqual(commits, [head])
            self.assertEqual(prov["predicate"]["buildDefinition"]["externalParameters"]["tag"], "v1.2.3")

            self.assertEqual(gate.verify(dist, out_a, "v1.2.3", repo_root=repo), 0)

    def test_cli_build_and_verify_roundtrip_and_missing_dist_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            repo = Path(tmpdir) / "repo"
            dist, _head = _init_temp_git_repo(repo)
            empty_dist = Path(tmpdir) / "empty-dist"
            empty_dist.mkdir()

            missing_proc = subprocess.run(
                [sys.executable, str(SCRIPT), "--verify", "--dist-dir", str(empty_dist)],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            self.assertNotEqual(missing_proc.returncode, 0)
            self.assertIn("RELEASE_VERIFY=FAIL", missing_proc.stderr)

            # Build via helper with repo_root=repo and verify CLI/JSON contents & verification
            self.assertEqual(gate.build(dist, None, dist_dir=dist, repo_root=repo), 0)
            sbom_path = next(dist.glob("*.sbom.json"))
            prov_path = next(dist.glob("*.provenance.json"))
            sbom_doc = json.loads(sbom_path.read_text(encoding="utf-8"))
            prov_doc = json.loads(prov_path.read_text(encoding="utf-8"))
            self.assertEqual(sbom_doc["bomFormat"], "CycloneDX")
            self.assertEqual(prov_doc["predicateType"], "https://slsa.dev/provenance/v1")
            self.assertEqual(gate.verify(dist, dist, None, repo_root=repo), 0)

    def test_verify_fails_on_tampered_artifact_sbom_provenance_or_revision_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            base = Path(tmpdir)
            repo = base / "repo"
            dist, _head = _init_temp_git_repo(repo, with_tag="v1.2.3")
            self.assertEqual(gate.build(dist, "v1.2.3", dist_dir=dist, repo_root=repo), 0)

            # 1a. Tampered artifact bytes (sidecar mismatch)
            art_tamper_repo = _copy_dir(repo, base / "tamper-art")
            wheel = next((art_tamper_repo / "dist").glob("*.whl"))
            wheel.write_bytes(wheel.read_bytes() + b"tamper")
            self.assertEqual(gate.verify(art_tamper_repo / "dist", art_tamper_repo / "dist", repo_root=art_tamper_repo), 1)

            # 1b. Tampered artifact bytes with re-computed sidecar (caught by SBOM & provenance digests)
            rehash_repo = _copy_dir(repo, base / "tamper-art-sidecar")
            wheel2 = next((rehash_repo / "dist").glob("*.whl"))
            wheel2.write_bytes(wheel2.read_bytes() + b"tamper")
            wheel2.with_suffix(wheel2.suffix + ".sha256").write_text(
                f"{gate.sha256_of(wheel2)}  {wheel2.name}\n", encoding="utf-8"
            )
            self.assertEqual(gate.verify(rehash_repo / "dist", rehash_repo / "dist", repo_root=rehash_repo), 1)

            # 2. Tampered SBOM (provenance subject digest mismatch)
            sbom_tamper_repo = _copy_dir(repo, base / "tamper-sbom")
            sbom_file = next((sbom_tamper_repo / "dist").glob("*.sbom.json"))
            sbom_doc = json.loads(sbom_file.read_text(encoding="utf-8"))
            sbom_doc["version"] = 99
            gate.write_json_lf(sbom_file, sbom_doc)
            self.assertEqual(gate.verify(sbom_tamper_repo / "dist", sbom_tamper_repo / "dist", repo_root=sbom_tamper_repo), 1)

            # 3. Tampered provenance gitCommit
            prov_tamper_repo = _copy_dir(repo, base / "tamper-prov")
            prov_file = next((prov_tamper_repo / "dist").glob("*.provenance.json"))
            prov_doc = json.loads(prov_file.read_text(encoding="utf-8"))
            prov_doc["predicate"]["runDetails"]["builder"]["version"]["gitCommit"] = "0" * 40
            gate.write_json_lf(prov_file, prov_doc)
            self.assertEqual(gate.verify(prov_tamper_repo / "dist", prov_tamper_repo / "dist", repo_root=prov_tamper_repo), 1)

            # 4a. Missing provenance file
            missing_prov_repo = _copy_dir(repo, base / "missing-prov")
            next((missing_prov_repo / "dist").glob("*.provenance.json")).unlink()
            self.assertEqual(gate.verify(missing_prov_repo / "dist", missing_prov_repo / "dist", repo_root=missing_prov_repo), 1)

            # 4b. Missing SBOM file
            missing_sbom_repo = _copy_dir(repo, base / "missing-sbom")
            next((missing_sbom_repo / "dist").glob("*.sbom.json")).unlink()
            self.assertEqual(gate.verify(missing_sbom_repo / "dist", missing_sbom_repo / "dist", repo_root=missing_sbom_repo), 1)

            # 5. Git revision mismatch (HEAD advanced after build)
            rev_repo = _copy_dir(repo, base / "rev-mismatch")
            (rev_repo / "README.txt").write_text("new commit\n", encoding="utf-8")
            subprocess.run(["git", "add", "README.txt"], cwd=str(rev_repo), check=True, capture_output=True)
            subprocess.run(["git", "commit", "-m", "advance HEAD"], cwd=str(rev_repo), check=True, capture_output=True)
            self.assertEqual(gate.verify(rev_repo / "dist", rev_repo / "dist", repo_root=rev_repo), 1)

            # 6. Version mismatch between VERSION and pyproject.toml
            ver_repo = _copy_dir(repo, base / "ver-mismatch")
            (ver_repo / "VERSION").write_text("9.9.9\n", encoding="utf-8")
            self.assertEqual(gate.verify(ver_repo / "dist", ver_repo / "dist", repo_root=ver_repo), 1)


if __name__ == "__main__":
    unittest.main()
