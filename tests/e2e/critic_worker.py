"""A scripted critic: the reviewer rail of Stage 4 as a worker under a lease (task M4-05, tier T2)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping, Sequence

from tests.e2e.host_driver import WorkerResult


def critic_worker(verdicts: Sequence[tuple[str, Sequence[Mapping[str, Any]]]] = (("PASS", ()),)):
    """A scripted critic. ``verdicts`` is one (verdict, findings) pair per attempt; the last one repeats."""
    calls: list[dict[str, Any]] = []

    def work(action: Mapping[str, Any], project: Path) -> WorkerResult:
        calls.append(dict(action["details"]["input"]))
        verdict, findings = verdicts[min(len(calls), len(verdicts)) - 1]
        return WorkerResult(
            payload={
                "schema_version": "ReviewCriticResult/v1",
                "status": "COMPLETED",
                "target_page": "architecture/",
                "verdict": verdict,
                "findings": [dict(f) for f in findings],
            }
        )

    work.calls = calls  # type: ignore[attr-defined]
    return work


def finalize_after_critic(driver: Any) -> dict[str, Any]:
    """From STAGE4: step so the critic job is dispatched, let the scripted critic answer, step once more, finalize."""
    action = driver.call("architect_run_step")["action"]
    if action.get("action") == "DISPATCH":
        driver.run_worker(action)
        driver.call("architect_run_step")
    return driver.call("architect_run_finalize")  # type: ignore[no-any-return]
