"""Handler-level role authorization for the MCP tools (KRN-011, SPEC_17 A-05/A-06, SPEC_19 S19.3).

Roles are resolved from `agents/*.md` front matter and `ROLE_TOKENS`: the
`orchestrator` / `orchestration_leader` maps to the Leader role; every other
registered agent id maps to Subagent; `user` is the human operator. Tool
authority per role is security policy held as constants (`TOOL_ROLES`). Hiding a
tool from `tools/list` is NOT authorization — every handler calls
`RoleAuthorizer.authorize` and is denied by default.
"""

from __future__ import annotations

from pathlib import Path

from architect_framework.domain.errors import SecurityError
from architect_framework.domain.models.agent_roles import (
    ROLE_TOKENS,
    default_agents_dir,
    default_owner_by_stage_from_agents,
    load_agents_from_dir,
)

# Policy: which role may invoke which tool. Deny-by-default: unknown tools are rejected.
TOOL_ROLES: dict[str, frozenset[str]] = {
    "architect_run_start": frozenset({"leader"}),
    "architect_run_step": frozenset({"leader"}),
    "architect_job_complete": frozenset({"subagent", "leader"}),
    "architect_ask_user": frozenset({"leader", "user"}),
    "architect_run_finalize": frozenset({"leader"}),
    "architect_runs_observe": frozenset({"leader", "subagent", "user"}),
    "architect_runs_control": frozenset({"leader"}),
    "architect_capabilities": frozenset({"leader", "subagent", "user"}),
    "architect_harness_probe": frozenset({"leader", "subagent", "user"}),
    "architect_doctor": frozenset({"leader", "user"}),
    "architect_skill": frozenset({"leader", "subagent", "user"}),
}

# Public role alias map: caller role token -> canonical role. Exposed as a public
# symbol so the interfaces layer never needs to import a private name.
ROLE_ALIASES = {
    "orchestrator": "leader",
    "orchestration_leader": "leader",
    "critic": "subagent",
    "harvester": "subagent",
    "worker": "subagent",
}


def _resolve_agents_dir(contracts_dir: Path | str | None, agents_dir: Path | str | None) -> Path:
    if agents_dir is not None:
        return Path(agents_dir).resolve()
    if contracts_dir is not None:
        base = Path(contracts_dir).resolve()
        if base.name == "agents" and base.is_dir():
            return base
        sibling = base.parent / "agents"
        if sibling.is_dir():
            return sibling
    return default_agents_dir()


class RoleAuthorizer:
    """Maps caller roles to tools using `agents/*.md` front matter and `TOOL_ROLES` policy constants."""

    def __init__(
        self,
        contracts_dir: Path | str | None = None,
        *,
        agents_dir: Path | str | None = None,
    ) -> None:
        self.contracts_dir = Path(contracts_dir).resolve() if contracts_dir is not None else None
        self.agents_dir = _resolve_agents_dir(contracts_dir, agents_dir)
        agents = load_agents_from_dir(self.agents_dir)
        self.leader_agent_id = default_owner_by_stage_from_agents(agents)["orchestration_leader"]
        self.agent_ids: frozenset[str] = frozenset(agents.keys())
        # Every registered non-leader agent is a valid subagent caller.
        self.subagent_ids: frozenset[str] = frozenset(a for a in self.agent_ids if a != self.leader_agent_id)

    def normalize_role(self, role: str) -> str:
        """Resolve a caller role string to leader | subagent | user; reject unknown roles."""
        r = str(role or "").strip().lower()
        r = ROLE_TOKENS.get(r, r)
        r = ROLE_ALIASES.get(r, r)
        if r == "leader":
            return "leader"
        if r == "user":
            return "user"
        if r == "subagent" or r in self.subagent_ids:
            return "subagent"
        if r == self.leader_agent_id.lower():
            return "leader"
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Unknown caller role: {role!r} (not registered in agents/*.md)")

    def authorize(self, tool: str, role: str) -> str:
        """Return the normalized role if allowed for `tool`; raise SecurityError otherwise."""
        allowed = TOOL_ROLES.get(tool)
        if allowed is None:
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Unknown tool: {tool}")
        normalized = self.normalize_role(role)
        if normalized not in allowed:
            raise SecurityError(
                "ERR-UNAUTHORIZED-WRITE",
                f"Role {normalized!r} is not allowed to invoke {tool} (allowed: {sorted(allowed)})",
            )
        return normalized

    @property
    def tool_count(self) -> int:
        return len(TOOL_ROLES)


__all__ = ["RoleAuthorizer", "ROLE_ALIASES", "TOOL_ROLES"]
