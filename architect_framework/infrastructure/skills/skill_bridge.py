"""Runtime Skill Bridge, O0-O8 Onboarding, Precedence Resolver, and Lifecycle Management.

Implements BRG-001..006, ONB-001..008, LIFE-001..006 (Phase VI, Master Plan V32).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

from typing import TYPE_CHECKING

from architect_framework.domain.utils.lazy_import import lazy_module

if TYPE_CHECKING:
    import jsonschema
else:
    jsonschema = lazy_module("jsonschema")

from architect_framework.domain.errors import (
    SchemaError,
    SecurityError,
)
from architect_framework.domain.ports.skill_bridge_port import SkillBridgePort
from architect_framework.infrastructure.security.secret_scanner import SecretScanner
from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog, FrameDescriptorLoader
from architect_framework.infrastructure.skills.skill_bridge_io import AAF_DIRNAME, _atomic_write
from architect_framework.infrastructure.skills.skill_bridge_types import (
    CapabilityDescriptor,
    CapabilitySnapshot,
    ContractOriginLedger,
    ResolvedNodeContractEnvelope,
)
from architect_framework.infrastructure.skills.skill_bridge_resolvers import (
    ParameterizedContractResolver,
    SharedTemplateAndAssetResolver,
)
from architect_framework.infrastructure.skills.skill_bridge_onboarding import SkillBridgeOnboardingSteps
from architect_framework.infrastructure.skills.skill_bridge_lifecycle import SkillBridgeLifecycleOps


class SkillBridge(SkillBridgeOnboardingSteps, SkillBridgeLifecycleOps, SkillBridgePort):
    """SkillBridge governing O0-O8 onboarding, capability snapshots, and lifecycle (BRG-001..006, ONB-001..008, LIFE-001..006)."""

    def __init__(
        self,
        workspace_root: Path | str,
        contracts_dir: Path | str | None = None,
        plugin_root: Path | str | None = None,
    ) -> None:
        self.workspace_root = Path(workspace_root).resolve()
        self.plugin_root = (
            Path(plugin_root).resolve()
            if plugin_root
            else Path(__file__).resolve().parent.parent.parent.parent
        )
        self.contracts_dir = (
            Path(contracts_dir).resolve()
            if contracts_dir
            else (
                self.workspace_root / "contracts"
                if (self.workspace_root / "contracts").exists()
                else self.plugin_root / "contracts"
            )
        )
        self.schemas_dir = (
            self.contracts_dir / "schemas"
            if (self.contracts_dir / "schemas").exists()
            else self.plugin_root / "contracts" / "schemas"
        )
        self.aaf_dir = self.workspace_root / AAF_DIRNAME
        self.aaf_dir.mkdir(parents=True, exist_ok=True)  # infrastructure cannot import the application helper; the server and key store write the .gitignore
        self.registry_file = self.aaf_dir / "skill-registry.json"
        self.installed_skills_dir = self.aaf_dir / "skills"
        self.staging_dir = self.aaf_dir / "staging"
        self.frame_catalog = FrameCatalog(self.workspace_root, self.plugin_root)
        self.secret_scanner = SecretScanner()
        self.shared_resolver = SharedTemplateAndAssetResolver(self.workspace_root, self.plugin_root)
        self.contract_resolver = ParameterizedContractResolver(
            self.workspace_root,
            self.plugin_root,
            self.contracts_dir,
            self.shared_resolver,
        )
        self._snapshots: dict[str, CapabilitySnapshot] = {}
        self._registry = self._load_registry()
        self._sync_active_pack_resolver()

    def _load_registry(self) -> dict[str, Any]:
        if self.registry_file.exists():
            try:
                return json.loads(self.registry_file.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise SchemaError(
                    "ERR-SCHEMA-VALIDATION-FAILED",
                    f"Skill registry {self.registry_file.name} is unreadable; fix or remove it: {exc}",
                ) from exc
        return {
            "schema_version": "aaf-skill-registry/v12",
            "active_package_id": None,
            "active_package_version": None,
            "active_package_digest": None,
            "installed_packages": {},
            "revoked_skills": {},
            "stale_skills": {},
        }

    def _save_registry(self) -> None:
        _atomic_write(self.registry_file, json.dumps(self._registry, indent=2), sync=True)
        self._sync_active_pack_resolver()

    def write_bootstrap_snapshot(self, payload: Mapping[str, Any], *, force: bool = False) -> Path:
        """Persist workspace bootstrap snapshot fields into skill-registry.json (S02.1 single writer)."""
        if self.registry_file.exists() and not force:
            return self.registry_file
        preserved_keys = (
            "schema_version",
            "active_package_id",
            "active_package_version",
            "active_package_digest",
            "installed_packages",
            "revoked_skills",
            "stale_skills",
        )
        preserved = {key: self._registry[key] for key in preserved_keys if key in self._registry}
        self._registry.update(dict(payload))
        self._registry.update(preserved)
        self._save_registry()
        return self.registry_file

    def _sync_active_pack_resolver(self) -> None:
        active_pkg_id = self._registry.get("active_package_id")
        active_ver = self._registry.get("active_package_version")
        if active_pkg_id and active_ver:
            pack_dir = self.installed_skills_dir / active_pkg_id / active_ver
            if pack_dir.exists():
                self.shared_resolver.external_package_root = pack_dir
                return
        self.shared_resolver.external_package_root = None

    def _get_active_skill(
        self,
        skill_id: str,
        projected_frame: Mapping[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        """Return installed metadata or one already-projected built-in frame.

        Frame metadata stays readable when no body exists. Execution state remains
        EMPTY_FRAME until a resolved body is present. ``projected_frame`` avoids
        rebuilding the full frame projection once per frame during bootstrap.
        """
        active_pkg_id = self._registry.get("active_package_id")
        if active_pkg_id:
            pkg = self._registry.get("installed_packages", {}).get(active_pkg_id, {})
            skills = pkg.get("skills", {})
            if skill_id in skills and skills[skill_id].get("status") == "ACTIVE":
                return skills[skill_id]
        try:
            projection = {"frames": [projected_frame]} if projected_frame is not None else self.frame_catalog.frame_projection()
            for frame in projection.get("frames", []):
                if not isinstance(frame, Mapping):
                    continue
                if frame.get("skill_id") != skill_id or frame.get("availability", {}).get("contract") != "VALID":
                    continue
                return {
                    "skill_id": skill_id,
                    "kind": frame.get("kind", ""),
                    "contract": self._load_frame_contract(skill_id, frame.get("rel_path", "")),
                    "contract_path": frame.get("provenance", {}).get("contract_path", ""),
                    "contract_sha256": frame.get("provenance", {}).get("contract_sha256", ""),
                    "body_sha256": "",
                    "has_body": frame.get("availability", {}).get("body") == "AVAILABLE",
                    "capability_state": frame.get("capability_state", "frame_only"),
                    "package_id": "frame-catalog",
                    "version": "descriptor",
                    "status": "FRAME",
                }
        except (OSError, SchemaError, SecurityError, ValueError):
            return None
        return None

    def _load_frame_contract(self, skill_id: str, rel_path: str) -> dict[str, Any]:
        if not rel_path:
            return {}
        folder = self.frame_catalog.exported_skills_dir / rel_path
        loaded = FrameDescriptorLoader(folder).load_descriptors()
        contract = loaded.get("skill-contract.yml", {}).get("parsed")
        return contract if isinstance(contract, dict) and contract.get("skill") == skill_id else {}

    def _get_skill_state(
        self,
        skill_id: str,
        projected_frame: Mapping[str, Any] | None = None,
    ) -> str:
        if skill_id in self._registry.get("revoked_skills", {}):
            return "REVOKED"
        active_meta = self._get_active_skill(skill_id, projected_frame)
        if active_meta:
            if not active_meta.get("has_body", True) or active_meta.get("capability_state") == "frame_only":
                return "EMPTY_FRAME"
            return "ACTIVE"
        return "EMPTY_FRAME"


__all__ = [
    "CapabilityDescriptor",
    "CapabilitySnapshot",
    "ContractOriginLedger",
    "ParameterizedContractResolver",
    "ResolvedNodeContractEnvelope",
    "SharedTemplateAndAssetResolver",
    "SkillBridge",
]
