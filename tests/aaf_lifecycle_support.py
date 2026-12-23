"""Shared helpers for AAF lifecycle regression tests (AAF-RG-001..015).

Rules enforced here (Addendum V2, no-fake-green):
- every workspace is an EMPTY temporary project created by the test itself;
  no fixture is copied into it and no pre-built ``.aaf`` is injected;
- the documented product entry points are real processes/objects
  (``scripts/architect_runtime.py`` CLI and the real ``ArchitectMcpServer``);
- positive filesystem evidence is read from the generated files themselves,
  never from ``Path('.aaf').exists()`` alone.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
RUNTIME_SCRIPT = REPO_ROOT / "scripts" / "architect_runtime.py"

# Products required by Addendum V2 s5.1/s5.2 for a fresh project.
STAGE0_REQUIRED = ("source-inventory.json", "project-passport.json", "source-snapshot.json")
STAGE1_REQUIRED = ("canonical-architecture-ledger.json", "coverage-ledger.json")
STAGE2_REQUIRED = ("tree-preview.json",)

SOURCE_INVENTORY_SCHEMA = "aaf-source-inventory/v1"
PROJECT_PASSPORT_SCHEMA = "aaf-project-passport/v3"
SOURCE_SNAPSHOT_SCHEMA = "aaf-source-snapshot/v2"
CANONICAL_LEDGER_SCHEMA = "aaf-canonical-ledger/v1"

# A documented `start` runs the Stage 0 producer and then dispatches the next stage,
# so the returned state may legitimately be the probing state or the already-dispatched
# harvesting state. M1-10 (D-06): when the deterministic rule cannot settle the project
# classification and no worker can be dispatched (a command-line start), the run waits in
# STAGE0_AWAITING_CLARIFICATION with an ASK_USER question; that is an honest wait, not a
# failure shape, and nothing is defaulted to pass. The equivalent assertion on that state
# (open question with options, no fabricated decision) is `assert_honest_wait` below.
ACCEPTED_START_STATES = ("STAGE0_PROBING", "STAGE1_HARVESTING", "STAGE0_AWAITING_CLARIFICATION")


def assert_honest_wait(testcase, payload: dict[str, Any]) -> None:
    """A start that waits for the person must say what it asks and must not have decided for them."""
    if payload.get("state") != "STAGE0_AWAITING_CLARIFICATION":
        return
    action = payload.get("action") or {}
    testcase.assertEqual(action.get("action"), "ASK_USER", payload)
    testcase.assertTrue((action.get("question") or {}).get("options"), "the question must offer the candidates")


def has_codegraph_binary() -> bool:
    """Return True when CodeGraph v1.6.5 binary is configured or discoverable on PATH."""
    configured = os.environ.get("AAF_CODEGRAPH_BIN", "").strip()
    if configured:
        return Path(configured).is_file()
    return bool(shutil.which("codegraph"))


def seed_billing_contracts(root: Path) -> Path:
    """Attach structured OpenAPI + SQL enum contracts matching billing/app.py when CodeGraph is absent."""
    docs = root / "docs"
    docs.mkdir(parents=True, exist_ok=True)
    (docs / "billing-contract.md").write_text(
        "# Billing Domain Contract\n\n"
        "The billing service MUST persist every invoice and validate state transitions.\n\n"
        "```yaml\n"
        "openapi: 3.0.0\n"
        "info: {title: Billing, version: 1.0.0}\n"
        "paths:\n"
        "  /invoices:\n"
        "    get: {summary: List invoices}\n"
        "    post: {summary: Create an invoice}\n"
        "  /invoices/{id}:\n"
        "    get: {summary: Read an invoice}\n"
        "components:\n"
        "  schemas:\n"
        "    Invoice:\n"
        "      type: object\n"
        "      properties:\n"
        "        id: {type: integer}\n"
        "        account_id: {type: integer}\n"
        "        status: {type: string, enum: [draft, issued, paid, void]}\n"
        "```\n\n"
        "```sql\n"
        "CREATE TYPE invoice_state AS ENUM ('draft', 'issued', 'paid', 'void');\n"
        "```\n",
        encoding="utf-8",
    )
    return root


def host_answers_clarification(
    workspace: Path, payload: dict[str, Any], *, text_fallback: str = "billing"
) -> tuple[subprocess.CompletedProcess[str], dict[str, Any]] | None:
    """When a Stage 0 step/start waits on ASK_USER, act as the host person picking an offered candidate."""
    action = payload.get("action") or {}
    if payload.get("state") != "STAGE0_AWAITING_CLARIFICATION" or action.get("action") != "ASK_USER":
        return None
    question = action.get("question") or {}
    request_id = str(question.get("request_id") or "")
    if not request_id:
        return None
    options = question.get("options") or []
    args = ["ask-user", "--request-id", request_id]
    if options:
        choice = next((o["option_id"] for o in options if o.get("option_id") != "none_of_these"), options[0]["option_id"])
        args += ["--option", str(choice)]
    elif question.get("allow_text"):
        args += ["--text", text_fallback]
    else:
        return None
    return run_cli_json(workspace, *args)


def advance_stage0_clarifications(
    workspace: Path, payload: dict[str, Any], *, text_fallback: str = "billing", max_questions: int = 4
) -> tuple[dict[str, Any], list[str]]:
    """Resolve open Stage 0 clarification requests cleanly and return the settled payload and observed states."""
    current = payload
    states: list[str] = []
    for _ in range(max_questions):
        answered = host_answers_clarification(workspace, current, text_fallback=text_fallback)
        if answered is None:
            break
        proc, next_payload = answered
        if proc.returncode != 0:
            raise AssertionError(f"ask-user failed during clarification: {proc.stdout}\n{proc.stderr}")
        current = next_payload
        if current.get("state"):
            states.append(str(current["state"]))
    return current, states


def host_runs_waiting_job(workspace: Path, payload: dict[str, Any]) -> bool:
    """A command-line step cannot dispatch a worker (D-07): it says WAIT. Play the host that runs that job.

    Returns True when a job was waiting and a scripted worker completed it under the lease the server handed out.
    """
    action = payload.get("action") or {}
    if action.get("action") != "WAIT" or not action.get("job_id"):
        return False
    from architect_framework.application.kernel.state_seal import StateSealManager
    from tests.e2e.host_driver import HostDriver
    from tests.e2e.test_decision_ladder_flow import verdict_worker
    from tests.e2e.test_stage1_audit_flow import audit_worker

    driver = HostDriver(workspace, workers={"decide": verdict_worker(), "audit": audit_worker()})
    dispatched = driver.call("architect_run_step")["action"]
    driver.run_worker(dispatched)
    StateSealManager(workspace).release_run_lock()
    return True


def make_empty_project(root: Path, *, with_sources: bool = True) -> Path:
    """Create a brand-new project directory. Nothing product-specific is copied."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "README.md").write_text(
        "# Fresh Project\n\nA clean project created by the AAF lifecycle test.\n", encoding="utf-8"
    )
    if with_sources:
        (root / "src").mkdir(exist_ok=True)
        (root / "src" / "app.py").write_text(
            '"""Entry module."""\n\n\ndef handle(request):\n    return {"status": "ok", "request": request}\n',
            encoding="utf-8",
        )
        (root / "docs").mkdir(exist_ok=True)
        (root / "docs" / "requirements.md").write_text(
            "# Requirements\n\n- The service must expose a request handler.\n", encoding="utf-8"
        )
    return root


def make_lifecycle_project(root: Path) -> Path:
    """Fresh project whose real sources satisfy the deterministic harvest demands.

    The files are generated by this test (never copied from a fixture) and contain a
    single bounded context (`billing`) with explicit entities, endpoints, persistence
    and lifecycle states so Stage 1 coverage can legitimately reach PASS and the
    lifecycle can progress to the Stage 2 tree preview.
    """
    root.mkdir(parents=True, exist_ok=True)
    (root / "README.md").write_text(
        "# Billing Service\n\nA clean project created by the AAF lifecycle test.\n", encoding="utf-8"
    )
    billing = root / "src" / "billing"
    billing.mkdir(parents=True, exist_ok=True)
    # M2-02: the skill is chosen from structure the frames declare (a web framework imported and declared, a database
    # driver declared), not from phrases, so this project states the framework it is built on.
    (root / "requirements.txt").write_text("fastapi==0.115.0\nsqlalchemy==2.0.36\n", encoding="utf-8")
    # M2-05: a bounded context comes from a module boundary, so the billing directory is a Python package.
    (billing / "__init__.py").write_text('"""Billing package."""\n', encoding="utf-8")
    (billing / "app.py").write_text(
        # P06-63 (S25.36): a lifecycle heading or a plain list is not read as states, so the demand stays unestablished;
        # the states are an Enum, which the Python reader decides as a state_set.
        '"""Billing entry module."""\n\nfrom enum import Enum\n\nfrom fastapi import FastAPI\n\napp = FastAPI()\n\n\n'
        "class InvoiceState(Enum):\n"
        "    DRAFT = 'draft'\n    ISSUED = 'issued'\n    PAID = 'paid'\n    VOID = 'void'\n\n\n"
        "def handle_invoice(request):\n"
        '    """The billing module MUST persist every invoice before issuing it."""\n'
        '    return {"status": "ok", "invoice": request}\n',
        encoding="utf-8",
    )
    (billing / "schema.sql").write_text(
        "CREATE TABLE invoice (\n"
        "    id INTEGER PRIMARY KEY,\n"
        "    account_id INTEGER NOT NULL,\n"
        "    status TEXT NOT NULL\n"
        ");\n\n"
        "CREATE TABLE invoice_line (\n"
        "    id INTEGER PRIMARY KEY,\n"
        "    invoice_id INTEGER NOT NULL REFERENCES invoice(id)\n"
        ");\n",
        encoding="utf-8",
    )
    (billing / "api.md").write_text(
        "# Billing API\n\n"
        "The billing service MUST expose invoice endpoints.\n\n"
        # M2-06: Stage 1 reads structure, not prose lines like `GET /invoices`, so the endpoints are an OpenAPI fragment.
        "```yaml\nopenapi: 3.0.0\ninfo: {title: Billing, version: 1.0.0}\npaths:\n"
        "  /invoices:\n    get: {summary: List invoices}\n    post: {summary: Create an invoice}\n"
        "  /invoices/{id}:\n    get: {summary: Read an invoice}\n```\n",
        encoding="utf-8",
    )
    (billing / "lifecycle.md").write_text(
        "# Invoice lifecycle\n\n"
        "The invoice aggregate MUST transition through its lifecycle states.\n\n"
        "state: draft, issued, paid, void\n",
        encoding="utf-8",
    )
    if not has_codegraph_binary():
        seed_billing_contracts(root)
    return root


def assert_no_preexisting_aaf(testcase, workspace: Path) -> None:
    testcase.assertFalse(
        (workspace / ".aaf").exists(),
        "test fixture must start as an empty project; no .aaf may be pre-injected",
    )


def _environment() -> dict[str, str]:
    env = dict(os.environ)
    # Never let a PYTHONPATH from the outer harness shadow the source checkout.
    env.pop("PYTHONPATH", None)
    # S05.7 #4: lifecycle tests exercise a supported host (DSH) unless testing explicit refusal.
    env.setdefault("DSH_SESSION_ID", "aaf-test-session")
    return env


def run_cli(workspace: Path, *args: str, timeout: int = 180) -> subprocess.CompletedProcess[str]:
    """Run the documented CLI entry point as a real process."""
    command = [sys.executable, str(RUNTIME_SCRIPT), "--workspace", str(workspace), *args]
    return subprocess.run(
        command,
        cwd=str(workspace),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        env=_environment(),
    )


def run_cli_json(
    workspace: Path, *args: str, timeout: int = 180
) -> tuple[subprocess.CompletedProcess[str], dict[str, Any]]:
    result = run_cli(workspace, *args, timeout=timeout)
    payload: dict[str, Any] = {}
    if result.returncode == 0 and result.stdout.strip():
        try:
            parsed = json.loads(result.stdout)
            if isinstance(parsed, dict):
                payload = parsed
        except json.JSONDecodeError:
            payload = {}
    return result, payload


def aaf_dir(workspace: Path) -> Path:
    return workspace / ".aaf"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def file_snapshot(workspace: Path) -> dict[str, dict[str, Any]]:
    """Map relative path -> {sha256, size, mtime} for every file under .aaf."""
    root = aaf_dir(workspace)
    snapshot: dict[str, dict[str, Any]] = {}
    if not root.is_dir():
        return snapshot
    for path in sorted(root.rglob("*")):
        if path.is_file():
            rel = path.relative_to(root).as_posix()
            stat = path.stat()
            snapshot[rel] = {
                "sha256": sha256_file(path),
                "size": stat.st_size,
                "mtime": stat.st_mtime,
            }
    return snapshot


def assert_json_artifact(testcase, workspace: Path, rel_name: str) -> dict[str, Any]:
    path = aaf_dir(workspace) / rel_name
    testcase.assertTrue(path.is_file(), f"required .aaf artifact missing: .aaf/{rel_name}")
    try:
        data = read_json(path)
    except json.JSONDecodeError as exc:  # pragma: no cover - failure path
        testcase.fail(f".aaf/{rel_name} is not valid JSON: {exc}")
    testcase.assertIsInstance(data, dict)
    return data


def assert_stage0_artifacts(testcase, workspace: Path) -> dict[str, dict[str, Any]]:
    """Assert the Addendum V2 Stage 0 product artifacts, with real content checks."""
    artifacts = {name: assert_json_artifact(testcase, workspace, name) for name in STAGE0_REQUIRED}
    inventory = artifacts["source-inventory.json"]
    snapshot = artifacts["source-snapshot.json"]
    passport = artifacts["project-passport.json"]

    testcase.assertEqual(inventory.get("schema_version"), SOURCE_INVENTORY_SCHEMA)
    testcase.assertEqual(passport.get("schema"), PROJECT_PASSPORT_SCHEMA)
    testcase.assertEqual(snapshot.get("schema_version"), SOURCE_SNAPSHOT_SCHEMA)

    files = inventory.get("files")
    testcase.assertIsInstance(files, list, "source-inventory.files must be a list of real source records")
    digest = inventory.get("source_snapshot_sha256")
    testcase.assertIsInstance(digest, str)
    testcase.assertRegex(digest or "", r"^[0-9a-f]{64}$", "source inventory must carry a real SHA-256")
    testcase.assertEqual(snapshot.get("snapshot_sha256"), digest)
    testcase.assertTrue(str(snapshot.get("snapshot_signature") or ""), "source snapshot must be signed")
    testcase.assertEqual(snapshot.get("source_count"), len(files))
    testcase.assertTrue(files, "a project with real sources must produce a non-empty source inventory")

    workspace_resolved = str(workspace.resolve())
    testcase.assertEqual(passport.get("workspace"), workspace_resolved)
    testcase.assertEqual(passport.get("schema"), PROJECT_PASSPORT_SCHEMA)
    testcase.assertRegex(str(passport.get("generated_at") or ""), r"^\d{4}-\d{2}-\d{2}T")
    return artifacts


def wait_until_aaf_exists(workspace: Path, timeout: float = 10.0) -> None:
    """Small bounded wait so a producer running in a host worker cannot race the assertion."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if aaf_dir(workspace).is_dir():
            return
        time.sleep(0.05)
