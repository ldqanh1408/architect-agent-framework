"""Tests for scripts/pin_dependencies.py and the installer's lock preflight (task M18-02).

WHAT THIS DEFENDS. `requirements.lock.txt` was a floor-pinned list of seven direct dependencies:
`pydantic>=2.0` and friends, with the transitive closure left to whatever pip resolved that day.
The file's own header said a hash-pinned lock was a later task. It is now this task, and the failure
mode to guard against is a green gate standing over an unpinned lock - the defect class the programme
exists to remove. So the tests below are mostly NEGATIVE: they build a broken lock and require the
gate and the installer to refuse it, each with an assertion that names what was refused.

The two claims that need the network (every hash is one the index publishes; every pin has a licence)
are tested against the index directly. They are skipped, explicitly and by name, when the index is
unreachable, rather than being allowed to pass quietly.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LOCK = REPO_ROOT / "requirements.lock.txt"
BOM = REPO_ROOT / "BOM.json"
SCRIPT = REPO_ROOT / "scripts" / "pin_dependencies.py"
INSTALLER = REPO_ROOT / "install.py"
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import pin_dependencies as gate  # noqa: E402


def index_reachable() -> bool:
    try:
        with urllib.request.urlopen("https://pypi.org/pypi/pydantic/json", timeout=15):
            return True
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def run_gate(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=600,
    )


# The floor-pinned lock exactly as it stood before this task: the file the gate must refuse.
FLOOR_PINNED = """\
# The locked dependency set for the isolated environment that install.py creates (task M16-01).
pydantic>=2.0
pyyaml>=6.0
packaging>=24
markdown-it-py>=3,<5
jsonschema>=4.20,<5
httpx>=0.27,<1
cryptography>=42
"""

# A pin with its hashes removed: the shape an edited-by-hand lock takes.
UNHASHED = """\
pydantic==2.14.3
pyyaml==6.0.3 \\
    --hash=sha256:0000000000000000000000000000000000000000000000000000000000000001
"""


class TheCommittedLockIsHashPinnedTests(unittest.TestCase):
    def test_the_lock_exists_and_every_pin_carries_a_hash(self) -> None:
        self.assertTrue(LOCK.is_file(), "requirements.lock.txt is missing")
        pins = gate.parse_lock(LOCK.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(pins), 7, "the lock must carry at least the seven direct dependencies")
        self.assertEqual(gate.unpinned_entries(pins), [], "a pin in the committed lock carries no hash")

    def test_every_direct_dependency_of_pyproject_is_pinned(self) -> None:
        pins = gate.parse_lock(LOCK.read_text(encoding="utf-8"))
        gate.require_floors_are_pins(pins, gate._direct_dependencies(gate._project()))

    def test_the_lock_carries_no_floating_specifier(self) -> None:
        text = LOCK.read_text(encoding="utf-8")
        body = [
            line.strip()
            for line in text.splitlines()
            if line.strip() and not line.lstrip().startswith("#") and not line.strip().startswith("--hash=")
        ]
        floating = [line for line in body if "==" not in line]
        self.assertEqual(floating, [], "the lock carries a requirement that is not an exact pin")

    def test_the_lock_pins_more_than_the_direct_dependencies(self) -> None:
        """A lock that stopped at seven pins would leave the closure to pip, which is what changed."""
        pins = gate.parse_lock(LOCK.read_text(encoding="utf-8"))
        direct = {
            gate._normalise(item.split(">")[0].split("=")[0].split("<")[0].split("[")[0])
            for item in gate._direct_dependencies(gate._project())
        }
        transitive = set(pins) - direct
        self.assertTrue(transitive, "the lock pins only the direct dependencies, so it is not a lock")
        for expected in ("pydantic-core", "httpx", "anyio", "rpds-py"):
            self.assertIn(expected, pins, f"{expected} is in the closure and is not pinned")

    def test_the_lock_is_lf_only(self) -> None:
        data = LOCK.read_bytes()
        self.assertNotIn(b"\r\n", data, "the lock carries CRLF; the repository rule is LF")
        self.assertTrue(data.endswith(b"\n"), "the lock does not end with a newline")


class TheBillOfMaterialsTests(unittest.TestCase):
    def test_a_bill_of_materials_is_committed_and_names_every_pin(self) -> None:
        self.assertTrue(BOM.is_file(), "BOM.json is missing")
        document = json.loads(BOM.read_text(encoding="utf-8"))
        self.assertEqual(document["schema"], gate.BOM_SCHEMA)
        pins = gate.parse_lock(LOCK.read_text(encoding="utf-8"))
        named = {component["name"] for component in document["components"]}
        self.assertEqual(named, set(pins), "the bill of materials does not name exactly the lock's pins")

    def test_no_component_has_an_unknown_licence(self) -> None:
        """The row's acceptance: 'the license check has 0 unknown licenses'."""
        document = json.loads(BOM.read_text(encoding="utf-8"))
        unknown = [c["name"] for c in document["components"] if not c.get("license")]
        self.assertEqual(unknown, [], f"these components have no declared licence: {unknown}")

    def test_every_component_records_the_digests_it_ships(self) -> None:
        document = json.loads(BOM.read_text(encoding="utf-8"))
        for component in document["components"]:
            self.assertTrue(component["sha256"], f"{component['name']} records no digest")
            self.assertEqual(component["sha256_count"], len(component["sha256"]), component["name"])


class TheGateRefusesTheOldLockTests(unittest.TestCase):
    """The bite proof. Each of these is a lock shape that used to be accepted."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def _lock(self, body: str) -> Path:
        path = self.root / "candidate.lock.txt"
        path.write_text(body, encoding="utf-8", newline="\n")
        return path

    def test_the_floor_pinned_lock_is_refused_and_the_unpinned_requirements_are_named(self) -> None:
        done = run_gate("--check", "--lock", str(self._lock(FLOOR_PINNED)), "--bom", str(self.root / "bom.json"))
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("LOCK_CHECK=FAIL", done.stderr)
        self.assertIn("not hash-pinned", done.stderr)
        self.assertIn("pydantic>=2.0", done.stderr, "the refusal must name the unpinned requirement")

    def test_a_pin_with_no_hash_is_refused_and_named(self) -> None:
        done = run_gate("--check", "--lock", str(self._lock(UNHASHED)), "--bom", str(self.root / "bom.json"))
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("carry no --hash", done.stderr)
        self.assertIn("pydantic==2.14.3", done.stderr)

    def test_an_empty_lock_is_refused(self) -> None:
        done = run_gate(
            "--check", "--lock", str(self._lock("# only a comment\n\n")), "--bom", str(self.root / "bom.json")
        )
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("no pins", done.stderr)

    def test_a_direct_dependency_missing_from_the_lock_is_refused(self) -> None:
        pins = gate.parse_lock(LOCK.read_text(encoding="utf-8"))
        self.assertIn("pyyaml", pins)
        with self.assertRaises(gate.LockError) as caught:
            gate.require_floors_are_pins(
                {name: record for name, record in pins.items() if name != "pyyaml"},
                gate._direct_dependencies(gate._project()),
            )
        self.assertIn("pyyaml", str(caught.exception))

    def test_a_failed_check_writes_no_bill_of_materials(self) -> None:
        bom = self.root / "bom.json"
        done = run_gate("--check", "--lock", str(self._lock(FLOOR_PINNED)), "--bom", str(bom))
        self.assertEqual(done.returncode, 1)
        self.assertFalse(bom.exists(), "a refused lock still wrote a bill of materials")


class TheGateRefusesAFabricatedHashTests(unittest.TestCase):
    """A hash that is not the index's is the one thing this task must never commit."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    @unittest.skipUnless(
        index_reachable(), "the package index is unreachable, so a fabricated hash cannot be told from a real one"
    )
    def test_a_hash_the_index_does_not_publish_is_refused(self) -> None:
        text = LOCK.read_text(encoding="utf-8")
        fabricated = text.replace("--hash=sha256:", "--hash=sha256:0000", 1)
        candidate = self.root / "fake.lock.txt"
        candidate.write_text(fabricated, encoding="utf-8", newline="\n")
        done = run_gate("--check", "--lock", str(candidate), "--bom", str(self.root / "bom.json"))
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("the index does not publish", done.stderr)
        self.assertIn("never invented", done.stderr)

    @unittest.skipUnless(index_reachable(), "the package index is unreachable")
    def test_a_pin_the_index_never_published_is_refused(self) -> None:
        with self.assertRaises(gate.LockError) as caught:
            gate.require_hashes_are_published(
                {
                    "not-a-real-package-name": {
                        "entries": [
                            {
                                "name": "not-a-real-package-name",
                                "version": "9.9.9",
                                "marker": "",
                                "hashes": ["0" * 64],
                                "line": 1,
                            }
                        ]
                    }
                }
            )
        self.assertIn("not-a-real-package-name", str(caught.exception))


class TheCommittedLockMatchesTheIndexTests(unittest.TestCase):
    @unittest.skipUnless(index_reachable(), "the package index is unreachable")
    def test_every_committed_hash_is_published_for_that_exact_version(self) -> None:
        """The strongest form of the claim: no hash in the lock is stale, foreign or invented."""
        pins = gate.parse_lock(LOCK.read_text(encoding="utf-8"))
        verified = gate.require_hashes_are_published(pins)
        self.assertEqual(len(verified), sum(len(record["entries"]) for record in pins.values()))

    @unittest.skipUnless(index_reachable(), "the package index is unreachable")
    def test_the_committed_gate_passes(self) -> None:
        done = run_gate("--check")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("LOCK_CHECK=PASS", done.stdout)
        self.assertIn("unknown_licenses=0", done.stdout)


class TheOfflineModeSaysWhatItDidNotCheckTests(unittest.TestCase):
    def test_offline_reports_a_pass_that_names_what_it_skipped(self) -> None:
        done = run_gate("--check", "--offline")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("PASS-OFFLINE", done.stdout)
        self.assertIn("the index was not read", done.stdout)
        self.assertNotIn("unknown_licenses=0", done.stdout, "an offline run must not claim a licence result")

    def test_offline_still_refuses_an_unpinned_lock(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            candidate = Path(name) / "old.lock.txt"
            candidate.write_text(FLOOR_PINNED, encoding="utf-8", newline="\n")
            done = run_gate("--check", "--offline", "--lock", str(candidate), "--bom", str(Path(name) / "bom.json"))
            self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
            self.assertIn("not hash-pinned", done.stderr)


class TheLockIsReadableByPipTests(unittest.TestCase):
    """A lock can carry every hash and still be one pip misreads. This is how that was found.

    The first version of this task's renderer wrote each hash on its own line without a trailing
    backslash. The gate passed, every digest was present and correct, and the real install failed
    with "THESE PACKAGES DO NOT MATCH THE HASHES FROM THE REQUIREMENTS FILE" - because pip joins
    continued lines and so enforced only the first hash of each entry. These tests fix that shape
    as a rule so it cannot come back.
    """

    def test_the_committed_lock_passes_the_pip_read_rule(self) -> None:
        text = LOCK.read_text(encoding="utf-8")
        gate.require_pip_can_read_the_lock(text, gate.parse_lock(text))

    def test_dropping_the_backslashes_is_refused_and_counted(self) -> None:
        text = LOCK.read_text(encoding="utf-8")
        broken = "\n".join(line[:-2] if line.endswith(" \\") else line for line in text.split("\n"))
        with self.assertRaises(gate.LockError) as caught:
            gate.require_pip_can_read_the_lock(broken, gate.parse_lock(broken))
        self.assertIn("not continuations of a requirement", str(caught.exception))

    def test_the_last_line_of_an_entry_needs_no_backslash(self) -> None:
        """The rule is 'every line but the last', so a well-formed two-hash entry must pass."""
        text = "pkg==1.0.0 \\\n    --hash=sha256:" + "a" * 64 + "\n"
        gate.require_pip_can_read_the_lock(text, gate.parse_lock(text))

    def test_a_marker_never_carries_a_continuation_character_inside_it(self) -> None:
        """A backslash inside the marker is its own pip error: 'Expected a marker variable'."""
        pins = gate.parse_lock(LOCK.read_text(encoding="utf-8"))
        for record in pins.values():
            for entry in record["entries"]:
                self.assertNotIn("\\", entry["marker"], f"{entry['name']} carries a continuation in its marker")
                self.assertFalse(entry["marker"].startswith(";"), f"{entry['name']} carries a doubled marker")

    def test_the_runnable_install_proves_the_lock_installs(self) -> None:
        """The end of the story: pip, in a fresh environment, with --require-hashes, accepts this lock.

        This is the assertion that the first version of this task would have failed. It is done with
        `--dry-run` so no package is downloaded twice and nothing is installed into the test process.
        """
        with tempfile.TemporaryDirectory() as name:
            env = Path(name) / "env"
            made = subprocess.run(
                [sys.executable, "-m", "venv", str(env)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
                timeout=300,
            )
            self.assertEqual(made.returncode, 0, made.stderr[-2000:])
            python = env / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
            self.assertTrue(python.is_file(), f"no interpreter at {python}")
            done = subprocess.run(
                [str(python), "-m", "pip", "install", "--require-hashes", "--dry-run", "--quiet", "-r", str(LOCK)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
                timeout=600,
            )
            output = done.stdout + done.stderr
            self.assertEqual(done.returncode, 0, output[-3000:])
            self.assertNotIn("DO NOT MATCH THE HASHES", output)


class TheInstallerRefusesAnUnpinnedLockTests(unittest.TestCase):
    """pip's --require-hashes would fail deep inside the install; the preflight must refuse first."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def _install(self, lock: Path) -> subprocess.CompletedProcess[str]:
        import importlib.util

        spec = importlib.util.spec_from_file_location("aaf_installer_lock_under_test", INSTALLER)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.check_lock(lock)

    def test_the_floor_pinned_lock_is_refused_by_the_preflight(self) -> None:
        lock = self.root / "old.lock.txt"
        lock.write_text(FLOOR_PINNED, encoding="utf-8", newline="\n")
        import importlib.util

        spec = importlib.util.spec_from_file_location("aaf_installer_lock_under_test_2", INSTALLER)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with self.assertRaises(module.Refusal) as caught:
            module.check_lock(lock)
        message = str(caught.exception)
        self.assertIn("not hash-pinned", message)
        self.assertIn("pydantic>=2.0", message)
        self.assertEqual(caught.exception.code, 2, "a preflight refusal exits 2 and writes nothing")

    def test_the_committed_lock_is_accepted_and_its_pins_are_counted(self) -> None:
        lines = self._install(LOCK)
        pins = [line for line in lines if not line.startswith("--hash=")]
        self.assertGreaterEqual(len(pins), 7, f"the installer read {len(pins)} pin(s) from the committed lock")
        self.assertTrue(
            all("==" in pin for pin in pins), f"the installer accepted a requirement that is not a pin: {pins[:3]}"
        )

    def test_the_installer_runs_pip_with_require_hashes(self) -> None:
        source = INSTALLER.read_text(encoding="utf-8")
        self.assertIn("--require-hashes", source, "the installer does not bind pip to the lock's digests")


if __name__ == "__main__":
    unittest.main()
