"""Lifecycle operations, snapshots and contract lock of the skill bridge (LIFE-001..006)."""

from __future__ import annotations

import hashlib
import json
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from typing import TYPE_CHECKING

from architect_framework.domain.utils.lazy_import import lazy_module

if TYPE_CHECKING:
    import jsonschema
else:
    jsonschema = lazy_module("jsonschema")

from architect_framework.domain.errors import (
    BridgeError,
)
from architect_framework.infrastructure.skills.skill_bridge_io import AAF_DIRNAME, _atomic_write
from architect_framework.infrastructure.skills.skill_bridge_types import (
    CapabilitySnapshot,
    ResolvedNodeContractEnvelope,
)


class SkillBridgeLifecycleOps:
    """Lifecycle, snapshot and authoring operations; used as a base class of SkillBridge."""

    # =========================================================================
    # Lifecycle Management (activate, deactivate, revoke, uninstall, snapshot)
    # =========================================================================

    def activate(self, skill_or_pack_id: str) -> dict[str, Any]:
        """Activate a package or skill."""
        if skill_or_pack_id in self._registry.get("installed_packages", {}):
            pkg = self._registry["installed_packages"][skill_or_pack_id]
            pkg["status"] = "ACTIVE"
            for s in pkg.get("skills", {}).values():
                s["status"] = "ACTIVE"
            self._registry["active_package_id"] = skill_or_pack_id
            self._registry["active_package_version"] = pkg.get("version", "v12")
            self._save_registry()
            return {"status": "ACTIVE", "target": skill_or_pack_id, "type": "package"}

        # Activate individual skill
        for pkg in self._registry.get("installed_packages", {}).values():
            skills = pkg.get("skills", {})
            if skill_or_pack_id in skills:
                skills[skill_or_pack_id]["status"] = "ACTIVE"
                if skill_or_pack_id in self._registry.get("revoked_skills", {}):
                    del self._registry["revoked_skills"][skill_or_pack_id]
                self._save_registry()
                return {"status": "ACTIVE", "target": skill_or_pack_id, "type": "skill"}

        raise BridgeError("ERR-STAGE-PRECONDITION-FAILED", f"Cannot activate uninstalled {skill_or_pack_id}")

    def deactivate(self, skill_or_pack_id: str) -> dict[str, Any]:
        """Deactivate a package or skill."""
        if skill_or_pack_id in self._registry.get("installed_packages", {}):
            pkg = self._registry["installed_packages"][skill_or_pack_id]
            pkg["status"] = "VERIFIED"
            for s in pkg.get("skills", {}).values():
                s["status"] = "VERIFIED"
            if self._registry.get("active_package_id") == skill_or_pack_id:
                self._registry["active_package_id"] = None
                self._registry["active_package_version"] = None
            self._save_registry()
            return {"status": "INACTIVE", "target": skill_or_pack_id, "type": "package"}

        for pkg in self._registry.get("installed_packages", {}).values():
            skills = pkg.get("skills", {})
            if skill_or_pack_id in skills:
                skills[skill_or_pack_id]["status"] = "VERIFIED"
                self._save_registry()
                return {"status": "INACTIVE", "target": skill_or_pack_id, "type": "skill"}

        raise BridgeError("ERR-STAGE-PRECONDITION-FAILED", f"Cannot deactivate uninstalled {skill_or_pack_id}")

    def revoke(self, skill_or_pack_id: str, reason: str = "") -> dict[str, Any]:
        """Revoke a package or skill; future runs cannot route it (LIFE-004)."""
        rev_entry = {
            "revoked_at": datetime.now(timezone.utc).isoformat(),
            "reason": reason or "Revoked by operator",
        }

        if skill_or_pack_id in self._registry.get("installed_packages", {}):
            pkg = self._registry["installed_packages"][skill_or_pack_id]
            pkg["status"] = "REVOKED"
            for sid, s in pkg.get("skills", {}).items():
                s["status"] = "REVOKED"
                self._registry.setdefault("revoked_skills", {})[sid] = rev_entry
            if self._registry.get("active_package_id") == skill_or_pack_id:
                self._registry["active_package_id"] = None
                self._registry["active_package_version"] = None
            self._save_registry()
            return {"status": "REVOKED", "target": skill_or_pack_id, "type": "package"}

        # Revoke individual skill
        self._registry.setdefault("revoked_skills", {})[skill_or_pack_id] = rev_entry
        for pkg in self._registry.get("installed_packages", {}).values():
            skills = pkg.get("skills", {})
            if skill_or_pack_id in skills:
                skills[skill_or_pack_id]["status"] = "REVOKED"
        self._save_registry()
        return {"status": "REVOKED", "target": skill_or_pack_id, "type": "skill"}

    def uninstall(self, package_id: str) -> dict[str, Any]:
        """Uninstall a package and retain the neutral descriptor-only skill frames (LIFE-005)."""
        if package_id not in self._registry.get("installed_packages", {}):
            raise BridgeError("ERR-STAGE-PRECONDITION-FAILED", f"Package {package_id} is not installed")

        # Deactivate if active
        if self._registry.get("active_package_id") == package_id:
            self._registry["active_package_id"] = None
            self._registry["active_package_version"] = None

        # Remove from registry
        del self._registry["installed_packages"][package_id]
        self._save_registry()

        # Delete physical installed package files
        pkg_dir = self.installed_skills_dir / package_id
        if pkg_dir.exists():
            shutil.rmtree(pkg_dir, ignore_errors=True)

        # Audit that all neutral frames and canonical shared assets remain intact (FRM-001..015, LIFE-005)
        report = self.frame_catalog.audit_frames_integrity()
        return {
            "status": "UNINSTALLED",
            "package_id": package_id,
            "frames_preserved": report.get("status") == "PASS",
        }

    def get_capability_snapshot(self, run_id: str | None = None) -> CapabilitySnapshot:
        """Return immutable capability snapshot pinned per run (INT-001, LIFE-002)."""
        effective_run_id = run_id or f"run-{uuid.uuid4().hex[:8]}"
        if effective_run_id in self._snapshots:
            return self._snapshots[effective_run_id]

        frames = self.frame_catalog.enumerate_leaf_frames()
        projection_by_skill = {
            frame.get("skill_id"): frame
            for frame in self.frame_catalog.frame_projection().get("frames", [])
            if isinstance(frame, Mapping) and frame.get("skill_id")
        }
        frame_inv: dict[str, str] = {}
        cap_states: dict[str, str] = {}
        missing_caps: list[str] = []
        active_skills: dict[str, Any] = {}

        for f in frames:
            sid = f["skill_id"]
            st = self._get_skill_state(sid, projection_by_skill.get(sid))
            frame_inv[sid] = st

            if st == "ACTIVE":
                cap_states[sid] = "available"
                active_skills[sid] = self._get_active_skill(sid) or {}
            elif st == "REVOKED":
                cap_states[sid] = "blocked"
                missing_caps.append(sid)
            else:
                cap_states[sid] = "frame_only"
                missing_caps.append(sid)

        # Calculate digests
        inv_str = json.dumps(frame_inv, sort_keys=True)
        inv_sha = hashlib.sha256(inv_str.encode("utf-8")).hexdigest()

        active_contracts_str = json.dumps(
            [v.get("contract_sha256", "") for v in active_skills.values()], sort_keys=True
        )
        manifest_sha = hashlib.sha256(active_contracts_str.encode("utf-8")).hexdigest()

        snapshot = CapabilitySnapshot(
            run_id=effective_run_id,
            snapshot_id=f"snap-{uuid.uuid4().hex[:12]}",
            created_at=datetime.now(timezone.utc).isoformat(),
            active_skills=active_skills,
            frame_inventory=frame_inv,
            capability_states=cap_states,
            missing_capabilities=missing_caps,
            contract_manifest_digest=manifest_sha,
            frame_inventory_digest=inv_sha,
        )

        self._snapshots[effective_run_id] = snapshot
        return snapshot

    def compute_tree_delta(
        self,
        old_slots: list[dict[str, Any]],
        new_slots: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Compute slot/owner changes during update/revoke without overwriting user files (LIFE-006)."""
        old_map = {s.get("path"): s for s in old_slots if s.get("path")}
        new_map = {s.get("path"): s for s in new_slots if s.get("path")}

        added = [p for p in new_map if p not in old_map]
        removed = [p for p in old_map if p not in new_map]
        modified = [p for p in new_map if p in old_map and new_map[p].get("owner") != old_map[p].get("owner")]

        return {
            "added_slots": added,
            "removed_slots": removed,
            "modified_owners": modified,
            "requires_user_approval": bool(added or removed or modified),
        }

    # =========================================================================
    # SkillBridgePort Protocol Implementations
    # =========================================================================

    def discover_slots(self, workspace: Path | None = None) -> Mapping[str, Any]:
        """Phase 1: Discover frame slots and resolved external skill payloads."""
        frames = self.frame_catalog.enumerate_leaf_frames()
        # One projection for all slots; projecting once per skill re-inspected the whole tree per slot.
        projected = {
            str(entry.get("skill_id")): entry
            for entry in self.frame_catalog.frame_projection().get("frames", [])
            if isinstance(entry, Mapping)
        }
        slots: dict[str, Any] = {}
        for f in frames:
            sid = f["skill_id"]
            st = self._get_skill_state(sid, projected.get(sid, {}))
            exec_mode = "skill_body_injected" if st == "ACTIVE" else "skeleton_only_empty_body"
            cap_state = "available" if st == "ACTIVE" else ("blocked" if st == "REVOKED" else "frame_only")
            slots[sid] = {
                "skill_id": sid,
                "kind": f["kind"],
                "group_id": f["group_id"],
                "state": st,
                "execution_mode": exec_mode,
                "capability_state": cap_state,
            }

        total_slots = len(frames)
        active_slots = sum(1 for s in slots.values() if s["state"] == "ACTIVE")
        empty_slots = sum(1 for s in slots.values() if s["state"] == "EMPTY_FRAME")
        revoked_slots = sum(1 for s in slots.values() if s["state"] == "REVOKED")

        return {
            "total_slots": total_slots,
            "active_slots": active_slots,
            "empty_slots": empty_slots,
            "revoked_slots": revoked_slots,
            "slots": slots,
            "frames": frames,
        }

    def resolve_node_envelope(
        self,
        owner_or_group: str,
        page_path: str,
        workspace: Path | None = None,
        *,
        page_class_hint: str = "overview",
        submodule: str = "core",
    ) -> ResolvedNodeContractEnvelope:
        """Phase 2 & 3: Resolve the 4-tier `ResolvedNodeContractEnvelope` and B-Template."""
        st = self._get_skill_state(owner_or_group)
        active_meta = self._get_active_skill(owner_or_group)
        return self.contract_resolver.resolve(
            owner_or_group=owner_or_group,
            page_path=page_path,
            active_skill_meta=active_meta,
            skill_state=st,
            page_class_hint=page_class_hint,
            submodule=submodule,
        )

    def build_authoring_brief(
        self,
        owner_or_group: str,
        page_path: str,
        workspace: Path | None = None,
        *,
        page_class_hint: str = "overview",
        submodule: str = "core",
    ) -> dict[str, Any]:
        """Phase 3: Build the decorated `InjectedAuthoringBrief` for Stage 3 authoring."""
        envelope = self.resolve_node_envelope(
            owner_or_group,
            page_path,
            workspace,
            page_class_hint=page_class_hint,
            submodule=submodule,
        )

        template_path = ""
        template_content = ""
        if envelope.asset_provenance:
            tpl_meta = envelope.asset_provenance[0]
            template_path = tpl_meta.get("resolved_path", "")
            if template_path and Path(template_path).exists():
                template_content = Path(template_path).read_text(encoding="utf-8")

        from architect_framework.application.workspace_layout import layout_for  # noqa: PLC0415

        token_map = {
            "{workspace}": self.workspace_root.as_posix(),
            "{output_root}": layout_for(self.workspace_root).output_root.as_posix(),
            "{plugin_root}": self.plugin_root.as_posix(),
            "{submodule}": submodule,
            "{skill_id}": owner_or_group,
            "{page_class}": envelope.page_class,
            "{page_path}": page_path,
            "{artifact_id}": envelope.artifact_id,
            "{id_prefix}": envelope.id_prefix,
            "{fitness_prefix}": envelope.fitness_prefix,
        }

        # Context injection
        injected_sections: dict[str, Any] = {}
        if envelope.execution_mode == "skill_body_injected":
            active_meta = self._get_active_skill(owner_or_group)
            if active_meta:
                skill_dir = Path(active_meta["installed_dir"])
                skill_md_path = skill_dir / "SKILL.md"
                if skill_md_path.exists():
                    injected_sections["skill_body"] = skill_md_path.read_text(encoding="utf-8")

        return {
            "artifact_id": envelope.artifact_id,
            "target_path": page_path,
            "page_class": envelope.page_class,
            "owner_skill_id": envelope.owner_skill_id,
            "execution_mode": envelope.execution_mode,
            "skill_state": envelope.skill_state,
            "capability_state": envelope.capability_state,
            "b_template_path": template_path,
            "b_template_content": template_content,
            "injected_sections": injected_sections,
            "origin_map": envelope.origin_map,
            "token_map": token_map,
            "required_depth_dimensions": ["authority", "contract", "consumers"],
            "id_prefix": envelope.id_prefix,
            "fitness_prefix": envelope.fitness_prefix,
            "owns": list(envelope.owns),
            "forbidden_writes": list(envelope.forbidden_writes),
            "slot_checklist": envelope.slot_checklist,
            "core_assurance": envelope.core_assurance,
            "specialist_assurance": envelope.specialist_assurance,
            "specialist_contract_available": envelope.specialist_contract_available,
            "missing_required_payload": envelope.missing_required_payload,
        }

    def write_contracts_lock(
        self,
        workspace: Path | str,
        nodes: list[Mapping[str, Any]],
        *,
        run_id: str = "",
    ) -> Path:
        """Persist the contracts lock and the envelope sidecars in the workspace state directory."""
        ws = Path(workspace).resolve()
        sidecar_dir = ws / AAF_DIRNAME / "skill-envelopes"
        sidecar_dir.mkdir(parents=True, exist_ok=True)

        lock_nodes: list[dict[str, Any]] = []
        max_inline_bytes = 2048

        for node in nodes:
            node_dict = node.to_dict() if hasattr(node, "to_dict") else dict(node)
            raw_json = json.dumps(node_dict, indent=2)
            art_id = node_dict.get("artifact_id", "node")

            if len(raw_json.encode("utf-8")) > max_inline_bytes:
                sidecar_path = sidecar_dir / f"{art_id}.json"
                _atomic_write(sidecar_path, raw_json, sync=True)
                digest = hashlib.sha256(raw_json.encode("utf-8")).hexdigest()
                lock_nodes.append(
                    {
                        "artifact_id": art_id,
                        "page_path": node_dict.get("page_path", ""),
                        "envelope_path": sidecar_path.relative_to(ws).as_posix(),
                        "envelope_sha256": digest,
                        "skill_state": node_dict.get("skill_state", ""),
                        "capability_state": node_dict.get("capability_state", ""),
                        "execution_mode": node_dict.get("execution_mode", ""),
                    }
                )
            else:
                lock_nodes.append(node_dict)

        lock_data = {
            "schema_version": "aaf-skill-contracts-lock/v12",
            "run_id": run_id or f"run-{uuid.uuid4().hex[:8]}",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "active_package_id": self._registry.get("active_package_id"),
            "total_nodes": len(nodes),
            "nodes": lock_nodes,
        }

        lock_file = ws / AAF_DIRNAME / "skill-contracts.lock.json"
        _atomic_write(lock_file, json.dumps(lock_data, indent=2), sync=True)
        return lock_file
