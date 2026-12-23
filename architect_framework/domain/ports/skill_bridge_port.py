"""Domain Port & Immutable Value Objects for the 2-Way Plugin <-> Skill Bridge (`SkillBridgePort`).

Implements GoF Bridge + Ports & Adapters Pattern (Master Plan 1 V12.0 Section 6.2.2):
Decouples the plugin core from the physical file layout of the agent skills.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping, Protocol


class SkillBridgePort(Protocol):
    """Port interface governing skill discovery, envelope resolution, and authoring briefs."""

    def discover_slots(self, workspace: Path | None = None) -> Mapping[str, Any]:
        """Phase 1: Discover all empty group slots and onboarded skills."""
        ...

    def resolve_node_envelope(
        self,
        owner_or_group: str,
        page_path: str,
        workspace: Path | None = None,
        *,
        page_class_hint: str = "overview",
        submodule: str = "core",
    ) -> Any:
        """Phase 2 & 3: Resolve the 4-tier `ResolvedNodeContractEnvelope` and B-Template."""
        ...

    def build_authoring_brief(
        self,
        owner_or_group: str,
        page_path: str,
        workspace: Path | None = None,
        *,
        page_class_hint: str = "overview",
        submodule: str = "core",
    ) -> Any:
        """Phase 3: Build the decorated `InjectedAuthoringBrief` for Stage 3 authoring."""
        ...

    def write_contracts_lock(
        self,
        workspace: Path | str,
        nodes: list[Mapping[str, Any]],
        *,
        run_id: str = "",
    ) -> Path:
        """Persist `.aaf/skill-contracts.lock.json` and `.aaf/skill-envelopes/*.json`."""
        ...
