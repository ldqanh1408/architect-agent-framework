"""Build run-state fixtures by DRIVING the real runtime, not by writing JSON (live copy, P05-31).

Ported from the frozen `tests/_frozen_console/ui/support/run_states.py` (task M14-01), which stays as it is for the
frozen Console tests. Only the `with_model=False` path is ported, the one the live suite uses, and each transition passes
`expected_version` as `RunFSM.transition_to` requires since P06-06 (2a5a9e35), as `tests/damaged_state_fixtures.py` does.

Every fixture is reached the only way a real workspace reaches it: by constructing `RunFSM` and walking the contract's
own `allowed_transitions` from UNINITIALIZED. A path that the contract does not allow raises.
"""

from __future__ import annotations

from pathlib import Path

import yaml

from architect_framework.application.fsm.run_fsm import RunFSM

# A state a fixture walk may END in but never pass through: `blocked_resolution.validate_blocked_exit` refuses to leave it
# without a RESOLVED event naming a marker. The frozen helper's breadth-first walk took it as a shortcut before P06-08.
BLOCKED = "BLOCKED_NEEDS_HUMAN"


def contract_states(contracts_dir: Path) -> list[str]:
    """The state list, read from the contract. Never a literal in this file."""
    document = yaml.safe_load((contracts_dir / "pipeline-fsm.yml").read_text(encoding="utf-8"))
    return list(document["states"])


def reachable_path(contracts_dir: Path, target: str) -> list[str]:
    """A shortest legal path from UNINITIALIZED to `target`, read from the contract's own transition table."""
    document = yaml.safe_load((contracts_dir / "pipeline-fsm.yml").read_text(encoding="utf-8"))
    allowed = {state: list(nexts) for state, nexts in (document.get("allowed_transitions") or {}).items()}
    start = "UNINITIALIZED"
    if target == start:
        return []
    seen: dict[str, str | None] = {start: None}
    queue = [start]
    while queue:
        state = queue.pop(0)
        if state == BLOCKED:
            continue  # leaving it needs a RESOLVED event naming a marker (S02.4, P06-08 bd8bd093); a walk does not pass through
        for nxt in allowed.get(state, []):
            if nxt in seen:
                continue
            seen[nxt] = state
            if nxt == target:
                path = [target]
                cursor: str | None = state
                while cursor is not None:
                    path.append(cursor)
                    cursor = seen[cursor]
                return list(reversed(path))[1:]
            queue.append(nxt)
    raise ValueError(f"the contract has no legal path from {start} to {target}")


def build_state(contracts_dir: Path, workspace: Path, target: str) -> Path:
    """Drive a fresh workspace to `target` through the real FSM and return the workspace root."""
    workspace = Path(workspace)
    workspace.mkdir(parents=True, exist_ok=True)
    fsm = RunFSM(contracts_dir, workspace)
    fsm.ensure_run_id()
    steps = reachable_path(contracts_dir, target)
    for step in steps:
        fsm.transition_to(step, reason="run-state fixture", expected_version=fsm.state_version)
    if not steps:
        # UNINITIALIZED is reached by taking no transition; persist it through the FSM's own bootstrap entry point so
        # the test reads a real state file rather than an empty workspace.
        fsm.ensure_persisted(reason="run-state fixture: the initial state")
    if fsm.current_state != target:
        raise AssertionError(f"walking the contract reached {fsm.current_state}, not {target}")
    return workspace
