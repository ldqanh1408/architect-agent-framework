"""Agent role tokens and `agents/*.md` front-matter loader (SPEC_17 A-05, A-06; SPEC_19 S19.3).

Single constant table for `ROLE_TOKENS` and port-backed YAML front-matter parsing
via `ContractSource.parse_yaml_string` so `domain/`, `application/`, and `scripts/`
share one source of truth without layering violations or a static team registry.
"""

from __future__ import annotations

from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping

from architect_framework.domain.errors import SchemaError

# SPEC_17 A-06: role_tokens becomes one constant table in domain/models.
ROLE_TOKENS: Mapping[str, str] = MappingProxyType(
    {
        "orchestration_leader": "architect-leader",
        "stage0_default_owner": "requirement-clarifier-agent",
        "stage1_default_owner": "harvester-analyst-agent",
        "stage1_auditor_owner": "harvest-auditor-agent",
        "stage2_default_owner": "system-architect-agent",
        "stage3_default_owner": "system-architect-agent",
        "stage4_default_owner": "spec-critic-agent",
        "stage4_consistency_owner": "consistency-auditor-agent",
        "default_reviewer_role": "architect-leader",
    }
)


def default_agents_dir() -> Path:
    """Return the repository's canonical `agents/` directory."""
    return Path(__file__).resolve().parents[3] / "agents"


def parse_agent_front_matter(text: str, *, source: str = "<memory>") -> dict[str, Any]:
    """Parse YAML front matter from an `agents/*.md` file via ContractSource (SPEC_19 S19.3)."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Agent file {source} is missing YAML front matter")
    end_idx = -1
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx < 0:
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Agent file {source} has unterminated YAML front matter")

    yaml_body = "\n".join(lines[1:end_idx])
    from architect_framework.domain.ports.contract_port import parse_yaml_string

    try:
        parsed = parse_yaml_string(yaml_body)
    except SchemaError as exc:
        raise SchemaError(
            "ERR-SCHEMA-VALIDATION-FAILED",
            f"Agent file {source} has invalid YAML front matter: {exc.message}",
        ) from exc

    if not isinstance(parsed, Mapping):
        raise SchemaError(
            "ERR-SCHEMA-VALIDATION-FAILED",
            f"Agent file {source} front matter must be a YAML mapping",
        )

    data: dict[str, Any] = {}
    for raw_key, value in parsed.items():
        if not isinstance(raw_key, str) or not raw_key.strip():
            raise SchemaError(
                "ERR-SCHEMA-VALIDATION-FAILED",
                f"Agent file {source} has an empty or non-string front-matter key: {raw_key!r}",
            )
        key = raw_key.strip()
        if key in data:
            raise SchemaError(
                "ERR-SCHEMA-VALIDATION-FAILED",
                f"Agent file {source} has a duplicate front-matter key: {key!r}",
            )
        data[key] = value
    return data


def load_agents_from_dir(agents_dir: Path | str | None = None) -> dict[str, dict[str, Any]]:
    """Load and validate all `agents/*.md` front matter records keyed by agent name."""
    root = Path(agents_dir).resolve() if agents_dir is not None else default_agents_dir()
    if not root.is_dir():
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Agents directory does not exist: {root}")
    md_files = sorted(p for p in root.glob("*.md") if p.is_file())
    if not md_files:
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Agents directory contains no *.md files: {root}")

    agents: dict[str, dict[str, Any]] = {}
    for md_path in md_files:
        meta = parse_agent_front_matter(md_path.read_text(encoding="utf-8"), source=str(md_path))
        name = meta.get("name")
        role = meta.get("role")
        stages = meta.get("stages")
        if not isinstance(name, str) or not name.strip():
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Agent file {md_path.name} missing required 'name' front matter")
        name = name.strip()
        if name != md_path.stem:
            raise SchemaError(
                "ERR-SCHEMA-VALIDATION-FAILED",
                f"Agent file {md_path.name} front-matter name {name!r} does not match file stem {md_path.stem!r}",
            )
        if not isinstance(role, str) or not role.strip():
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Agent file {md_path.name} missing required 'role' front matter")
        role = role.strip()
        if not isinstance(stages, list) or not stages:
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Agent file {md_path.name} missing required non-empty 'stages' list")
        if any(not isinstance(stage, str) or not stage.strip() for stage in stages):
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Agent file {md_path.name} has an invalid stage identifier")
        agents[name] = {
            "role": role,
            "stages": [str(s).strip() for s in stages if str(s).strip()],
        }
    return agents


def default_owner_by_stage_from_agents(agents: Mapping[str, Mapping[str, Any]]) -> dict[str, str]:
    """Derive `default_owner_by_stage` from each agent's `role` and `stages` front matter (SPEC_17 A-06)."""
    orchestrators = [
        name for name, meta in agents.items() if str(meta.get("role") or "").strip().lower() == "orchestrator"
    ]
    if len(orchestrators) != 1:
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "Agent front matter must declare exactly one orchestrator")
    by_stage: dict[str, str] = {}
    for name, meta in sorted(agents.items()):
        role = str(meta.get("role") or "").strip().lower()
        stages = {str(s).strip().lower() for s in (meta.get("stages") or [])}
        if role == "orchestrator":
            by_stage["orchestration_leader"] = name
            continue
        if "stage0" in stages:
            by_stage["stage0_clarification"] = name
        if "stage1" in stages:
            if role == "harvest_auditor":
                by_stage["stage1_auditing"] = name
            else:
                by_stage["stage1_harvesting"] = name
        if "stage2" in stages:
            by_stage["stage2_tree_solving"] = name
        if "stage3" in stages:
            by_stage["stage3_wave_authoring"] = name
        if "stage4" in stages:
            if role == "consistency_auditor":
                by_stage["stage4_consistency"] = name
            else:
                by_stage["stage4_verification"] = name
    return by_stage


__all__ = [
    "ROLE_TOKENS",
    "default_agents_dir",
    "default_owner_by_stage_from_agents",
    "load_agents_from_dir",
    "parse_agent_front_matter",
]
