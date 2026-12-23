"""Port through which domain and application code read contracts and YAML documents."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping, Protocol

from architect_framework.domain.errors import SchemaError
from architect_framework.domain.models.agent_roles import (
    ROLE_TOKENS,
    default_owner_by_stage_from_agents,
    load_agents_from_dir,
)


class ContractSource(Protocol):
    def load(self, contract_id: str) -> Mapping[str, Any]:
        """The parsed, schema-validated contract. Raises when it is missing or invalid."""
        ...

    def parse_yaml_string(self, text: str) -> Any:
        """Parse a YAML string through the contract gateway."""
        ...

    def load_yaml_file(self, path: Path) -> Any:
        """Parse a YAML file on disk through the contract gateway."""
        ...


_bound: ContractSource | None = None


def bind_contract_source(source: ContractSource | None) -> ContractSource | None:
    """Bind `source` and return the previous one (so a test can restore it)."""
    global _bound
    previous, _bound = _bound, source
    return previous


def load_contract(contract_id: str) -> Mapping[str, Any]:
    if _bound is None:
        raise RuntimeError("no ContractSource bound; import architect_framework (its bootstrap binds one)")
    return _bound.load(contract_id)


def parse_yaml_string(text: str) -> Any:
    """Parse a YAML string through the bound ContractSource (preserving domain-pure)."""
    if _bound is None:
        raise RuntimeError("no ContractSource bound; import architect_framework (its bootstrap binds one)")
    return _bound.parse_yaml_string(text)


def default_stage_owner(stage_key: str = "stage3_wave_authoring") -> str:
    """Resolve the Dedicated Plugin Agent ID for `stage_key` from `agents/*.md` stages front matter (SPEC_17 A-06)."""
    by_stage = default_owner_by_stage_from_agents(load_agents_from_dir())
    if stage_key not in by_stage:
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"No agent declares the owner for stage {stage_key!r}")
    val = str(by_stage[stage_key])
    for k, v in ROLE_TOKENS.items():
        val = val.replace("{" + str(k) + "}", str(v))
    return val


def leader_agent_id() -> str:
    """Resolve the orchestration leader agent ID from `agents/*.md` front matter (SPEC_17 A-06)."""
    return default_stage_owner("orchestration_leader")
