"""Journey helpers for the Stage 4 critic and for repair (tasks M4-05, M4-06, tier T2)."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any, Mapping

from tests.e2e.critic_worker import critic_worker
from tests.e2e.host_driver import HostDriver, WorkerResult
from tests.e2e.test_gj1_fresh_project_to_finalized import ORDERS, WORKERS, author_worker


def finding(page: str, message: str = "section 4 does not name the responsibilities of the context") -> dict[str, Any]:
    return {"severity": "major", "error_code": "ERR-SPINE-INCOMPLETE", "message": message, "target_page": page}


def revising_author(action: Mapping[str, Any], project: Path) -> WorkerResult:
    """The scripted author, except that a page which already exists comes back revised (a different digest)."""
    result = author_worker(action, project)
    for page in result.pages or {}:
        if (project / page).is_file():
            result.pages[page] += "\nRevision: updated after the change.\n"
    return result


def project_at_stage4(extra_workers: Mapping[str, Any] | None = None, authors: Any = None) -> tuple[HostDriver, Path]:
    """A fresh ORDERS project driven to STAGE4_VERIFICATION_AND_JEV with every page authored; no critic has run."""
    root = Path(tempfile.mkdtemp()) / "orders"
    (root / "docs").mkdir(parents=True)
    (root / "docs" / "orders.md").write_text(ORDERS, encoding="utf-8")
    workers = {**WORKERS, "wave": authors or author_worker, **dict(extra_workers or {})}
    driver = HostDriver(root, workers=workers, answers={"approve_tree": "approve", "contexts": "orders"})
    driver.drive(goal="document this project", max_steps=30, stop_states=("STAGE4_VERIFICATION_AND_JEV",))
    return driver, root


def run_critic(driver: HostDriver) -> dict[str, Any]:
    """Step the run; the server dispatches the critic job under a lease; the scripted critic answers it."""
    step: dict[str, Any] = {}
    for _ in range(3):  # a step may first announce the stage change; the critic job comes with a lease
        step = driver.call("architect_run_step")
        action = step["action"]
        if action.get("action") == "DISPATCH" and action.get("lease"):
            return driver.run_worker(action)
        if action.get("action") != "DISPATCH":
            break
    return step


def finalized_project(authors: Any = None) -> tuple[HostDriver, Path]:
    driver, root = project_at_stage4({"review": critic_worker()}, authors)
    run_critic(driver)
    driver.call("architect_run_step")
    driver.call("architect_run_finalize")
    return driver, root
