"""Harness Port, Descriptor & Dispatch Plan Models (`domain/ports/harness_port.py` — `PRE-N4` / `N4`, V18.2).

Defines the pure hexagonal port (`HarnessPort`), declarative `HarnessDescriptor` value object,
neutral `DispatchPlan` value object, and `SessionLogSpec` without referencing any concrete host harness identifier.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Mapping, Protocol, runtime_checkable

@dataclass(frozen=True)
class SessionLogSpec:
    """Declarative specification of a host harness session log location and field mapping."""

    home_glob_patterns: tuple[str, ...] = ()
    compression: str = "none"
    field_paths: Mapping[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize session log spec to a dictionary."""
        return {
            "home_glob_patterns": list(self.home_glob_patterns),
            "compression": self.compression,
            "field_paths": dict(self.field_paths),
        }

@dataclass(frozen=True)
class DispatchPlan:
    """Harness-neutral subagent wave dispatch plan returned by `HarnessPort.render_dispatch`."""

    harness_id: str
    strategy_kind: str
    tool: str
    run_in_background: bool
    max_parallel: int | None
    instruction: str
    args: dict[str, Any] = field(default_factory=dict)
    script: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize dispatch plan to a dictionary."""
        data = asdict(self)
        if self.script is None:
            data.pop("script", None)
        return data

@dataclass(frozen=True)
class HarnessDescriptor:
    """Immutable declarative descriptor loaded from `contracts/harnesses/*.yml` (`PRE-N4`, `N4`)."""

    id: str
    display_name: str
    provenance: str = "unverified"
    plugin_manifest_rel: str = ""
    config_dirs: tuple[str, ...] = ()
    workspace_doc_ignore_files: tuple[str, ...] = ()
    plugin_root_env_vars: tuple[str, ...] = ()
    project_dir_env_vars: tuple[str, ...] = ()
    plugin_data_env_vars: tuple[str, ...] = ()
    detect_env_vars: tuple[str, ...] = ()
    subagent_hook_env: Mapping[str, Any] = field(default_factory=dict)
    skill_dirs: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    dispatch_strategy: Mapping[str, Any] = field(default_factory=dict)
    session_log: Mapping[str, Any] = field(default_factory=dict)
    mcp_profile: Mapping[str, Any] = field(default_factory=dict)
    mcp_install: str = "manual"
    enforcement_tier: str = "server"
    hook_events: Mapping[str, str] = field(default_factory=dict)
    hook_entrypoint: str = ""
    observability: tuple[str, ...] = ()
    evidence: tuple[str, ...] = ()
    model_adapter: Mapping[str, Any] = field(default_factory=dict)
    truth_table_exceptions: tuple[Mapping[str, str], ...] = ()

@runtime_checkable
class HarnessPort(Protocol):
    """Hexagonal port representing any host agent harness (`N4`, Section 7)."""

    @property
    def descriptor(self) -> HarnessDescriptor:
        """Return underlying declarative `HarnessDescriptor`."""
        ...

    @property
    def id(self) -> str:
        """Return unique harness identifier declared in the descriptor."""
        ...

    @property
    def display_name(self) -> str:
        """Return human-readable harness display name."""
        ...

    @property
    def provenance(self) -> str:
        """Return descriptor provenance (`verified`, `documented`, or `unverified`)."""
        ...

    @property
    def config_dirs(self) -> tuple[str, ...]:
        """Return workspace/user configuration directory names."""
        ...

    @property
    def plugin_root_env_vars(self) -> tuple[str, ...]:
        """Return environment variable names that hold the plugin root path."""
        ...

    @property
    def project_dir_env_vars(self) -> tuple[str, ...]:
        """Return environment variable names that hold the project directory path."""
        ...

    @property
    def plugin_data_env_vars(self) -> tuple[str, ...]:
        """Return environment variable names that hold the plugin data directory."""
        ...

    @property
    def detect_env_vars(self) -> tuple[str, ...]:
        """Return environment variable names used to detect this harness."""
        ...

    @property
    def subagent_hook_env(self) -> Mapping[str, Any]:
        """Return subagent hook environment variable mapping."""
        ...

    @property
    def workspace_skill_dirs(self) -> tuple[str, ...]:
        """Return workspace-relative skill directory paths."""
        ...

    @property
    def home_skill_dirs(self) -> tuple[str, ...]:
        """Return user-home-relative skill directory paths."""
        ...

    @property
    def commands_home_dirs(self) -> tuple[str, ...]:
        """Return user-home-relative command/prompt directory paths."""
        ...

    @property
    def session_log_spec(self) -> SessionLogSpec:
        """Return declarative session log specification."""
        ...

    def matches(self, env: Mapping[str, str]) -> bool:
        """Return True iff `env` matches this harness's detection variables."""
        ...

    def is_active_in_env(
        self,
        env: Mapping[str, str] | None = None,
        workspace: Path | None = None,
    ) -> bool:
        """Return True iff `env` or `workspace` matches this harness."""
        ...

    def resolve_subagent_provenance(
        self,
        env: Mapping[str, str] | None = None,
    ) -> dict[str, Any]:
        """Resolve subagent session provenance from environment variables."""
        ...

    def build_parallel_dispatch_plan(
        self,
        batches: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Build a dictionary representation of the parallel wave dispatch plan."""
        ...

    def render_dispatch(self, batches: list[dict[str, Any]]) -> DispatchPlan:
        """Render a harness-neutral `DispatchPlan` for the given wave `batches`."""
        ...

