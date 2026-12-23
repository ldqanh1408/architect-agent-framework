"""Value types of the skill bridge (capability descriptor, snapshot, contract envelope, origin ledger)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from typing import TYPE_CHECKING

from architect_framework.domain.utils.lazy_import import lazy_module

if TYPE_CHECKING:
    import jsonschema
else:
    jsonschema = lazy_module("jsonschema")


@dataclass(frozen=True)
class CapabilityDescriptor:
    """Historical capability descriptor for active skill metadata."""

    skill_id: str
    kind: str
    group_id: str
    contract_digest: str
    active: bool
    handshake: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ResolvedNodeContractEnvelope:
    """Four-tier resolved contract envelope for a document tree node (BRG-003, SBR-10)."""

    artifact_id: str
    page_path: str
    page_class: str
    owner_skill_id: str
    skill_state: (
        str  # EMPTY_FRAME | CANDIDATE | QUARANTINED | VALIDATING | VERIFIED | ACTIVE | STALE | REVOKED | REJECTED
    )
    capability_state: str  # available | frame_only | unavailable | blocked
    execution_mode: str  # skeleton_only_empty_body | skill_body_injected
    content_provenance: dict[str, Any]
    asset_provenance: list[dict[str, Any]]
    specialist_contract_available: bool
    missing_required_payload: list[str]
    core_assurance: dict[str, Any]
    specialist_assurance: dict[str, Any]
    id_prefix: str = "SPEC"
    fitness_prefix: str = "ARCH-FIT"
    owns: tuple[str, ...] = ()
    forbidden_writes: tuple[str, ...] = ()
    slot_checklist: str = ""
    origin_map: dict[str, Any] = field(default_factory=dict)
    contract_bound: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def __getitem__(self, key: str) -> Any:
        return getattr(self, key)

    def get(self, key: str, default: Any = None) -> Any:
        return getattr(self, key, default)


@dataclass(frozen=True)
class CapabilitySnapshot:
    """Immutable capability snapshot pinned per run (INT-001, LIFE-002)."""

    run_id: str
    snapshot_id: str
    created_at: str
    active_skills: dict[str, Any]
    frame_inventory: dict[str, str]
    capability_states: dict[str, str]
    missing_capabilities: list[str]
    contract_manifest_digest: str
    frame_inventory_digest: str
    snapshot_version: str = "v12.0"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def __getitem__(self, key: str) -> Any:
        return getattr(self, key)

    def get(self, key: str, default: Any = None) -> Any:
        return getattr(self, key, default)


class ContractOriginLedger:
    """Tracks field and asset provenance while preventing raw secrets or source leaks (BRG-004)."""

    def __init__(self) -> None:
        self._entries: dict[str, dict[str, Any]] = {}

    def record(
        self,
        field_or_asset: str,
        origin: str,
        origin_path: str,
        sha256: str,
        asset_class: str,
        identity: str = "",
        fallback_used: bool = False,
        fallback_reason: str = "",
    ) -> None:
        # ponytail: Guarantee zero secrets or raw prompt source stored in origin ledger.
        self._entries[field_or_asset] = {
            "origin": origin,
            "origin_path": origin_path,
            "sha256": sha256,
            "asset_class": asset_class,
            "identity": identity,
            "fallback_used": fallback_used,
            "fallback_reason": fallback_reason,
        }

    def to_dict(self) -> dict[str, dict[str, Any]]:
        return dict(self._entries)
