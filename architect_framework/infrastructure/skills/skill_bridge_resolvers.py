"""Shared template, asset and parameterized contract resolvers of the skill bridge."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from typing import TYPE_CHECKING

from architect_framework.domain.utils.lazy_import import lazy_module

if TYPE_CHECKING:
    import jsonschema
else:
    jsonschema = lazy_module("jsonschema")

from architect_framework.domain.errors import (
    BridgeError,
    SecurityError,
)
from architect_framework.infrastructure.skills.asset_resolver import ResolvedAsset, required_template
from architect_framework.infrastructure.skills.frame_catalog_io import CANONICAL_SHARED_ROOT
from architect_framework.infrastructure.skills.skill_bridge_types import (
    ContractOriginLedger,
    ResolvedNodeContractEnvelope,
)


class SharedTemplateAndAssetResolver:
    """Class-aware asset resolver enforcing class boundaries and path safety (BRG-005, BRG-006)."""

    def __init__(
        self,
        workspace_root: Path,
        plugin_root: Path,
        external_package_root: Path | None = None,
    ) -> None:
        self.workspace_root = workspace_root.resolve()
        self.plugin_root = plugin_root.resolve()
        self.external_package_root = external_package_root.resolve() if external_package_root else None
        self.shared_templates_dir = self.plugin_root / "skills" / "_shared" / "assets"
        self.shared_descriptors_dir = self.plugin_root / CANONICAL_SHARED_ROOT
        self.bundled_assets_dir = self.shared_descriptors_dir / "assets"

    def resolve(
        self,
        template_id: str,
        asset_class: str = "frame_safe",
        page_class: str = "",
        ledger: ContractOriginLedger | None = None,
        skill_root: Path | None = None,
        leaf_folder: Path | None = None,
    ) -> ResolvedAsset:
        if template_id.startswith(("_shared/assets/", "skills/_shared/assets/")):
            clean_name = Path(template_id).name
        elif ".." in template_id or "/" in template_id or "\\" in template_id:
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Path traversal in template identity: {template_id}")
        else:
            clean_name = template_id if template_id.endswith(".md") else f"{template_id}.md"

        if self.shared_descriptors_dir.exists() and (self.shared_descriptors_dir / clean_name).exists():
            raise BridgeError(
                "ERR-SCHEMA-VALIDATION-FAILED",
                f"exported_skills/_shared/{clean_name} belongs to canonical shared content, not runtime assets.",
            )

        candidates: list[tuple[Path, str]] = []
        if leaf_folder:
            candidates.append((Path(leaf_folder) / clean_name, "leaf"))
        if skill_root:
            candidates.append((skill_root / "_shared" / "assets" / clean_name, "root_shared"))
            candidates.append((skill_root / "assets" / clean_name, "skill_package"))
        if self.external_package_root:
            candidates.extend(
                (
                    (self.external_package_root / "_shared" / "assets" / clean_name, "external_package"),
                    (self.external_package_root / "assets" / clean_name, "external_package"),
                )
            )
        if self.bundled_assets_dir.exists():
            candidates.append((self.bundled_assets_dir / clean_name, "plugin_shared"))
        candidates.append((self.shared_templates_dir / clean_name, "plugin_shared"))

        # Non-default resource classes are required resources: no fallback is allowed.
        if asset_class != "frame_safe":
            candidates = [c for c in candidates if c[1] in ("leaf", "root_shared", "skill_package", "external_package")]

        for candidate, origin in candidates:
            if not candidate.is_file() or candidate.is_symlink():
                continue
            roots = {"skill_package": skill_root, "root_shared": skill_root, "external_package": self.external_package_root, "leaf": leaf_folder}
            self._assert_within_root(candidate, roots.get(origin) or self.plugin_root)
            digest = hashlib.sha256(candidate.read_bytes()).hexdigest()
            result = ResolvedAsset(
                asset_id=template_id,
                asset_class=asset_class,
                origin=origin,
                resolved_path=candidate.as_posix(),
                sha256=digest,
                expected_identity=template_id,
            )
            if ledger:
                ledger.record("template", origin, result.resolved_path, digest, asset_class, template_id)
            return result

        if asset_class != "frame_safe":
            raise BridgeError("ERR-SCHEMA-VALIDATION-FAILED", f"Required resource '{template_id}' is unavailable")
        raise BridgeError("ERR-ASSET-NOT-FOUND", f"Template {template_id} for page class {page_class!r} is unavailable")

    def resolve_slot_template(
        self,
        slot: dict[str, Any],
        leaf_folder: Path | None = None,
        skill_root: Path | None = None,
        ledger: ContractOriginLedger | None = None,
    ) -> ResolvedAsset | None:
        """Resolves template for a slot per SPEC_10 S10.8 and SPEC_17 S17.3."""
        from architect_framework.domain.frame_constants import NON_PROSE_SLOT_KINDS  # noqa: PLC0415

        kind = slot.get("kind", "")
        if kind in NON_PROSE_SLOT_KINDS:
            return None

        template_ref = slot.get("template")
        page_class = slot.get("page_class")
        if not template_ref and not page_class:
            path = slot.get("path", "")
            raise BridgeError("ERR-FRAME-INVALID", f"Slot {path!r} has neither template nor page_class (reason: template)")

        template_ref = required_template(slot, page_class or "")

        return self.resolve(
            template_ref,
            asset_class="frame_safe",
            page_class=page_class or "",
            ledger=ledger,
            skill_root=skill_root,
            leaf_folder=leaf_folder,
        )

    def headings_for_slot(
        self,
        slot: dict[str, Any],
        leaf_folder: Path | None = None,
        skill_root: Path | None = None,
    ) -> list[str]:
        """Return required H2 headings in order for a slot (SPEC_17 S17.3)."""
        resolved = self.resolve_slot_template(slot, leaf_folder=leaf_folder, skill_root=skill_root)
        if resolved is None:
            return []
        from architect_framework.infrastructure.skills.asset_resolver import extract_template_headings
        return extract_template_headings(resolved)

    @staticmethod
    def _assert_within_root(target: Path, root: Path) -> None:
        try:
            target.resolve().relative_to(root.resolve())
        except ValueError:
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Path {target} escapes root {root}")


class ParameterizedContractResolver:
    """Resolves node contracts per field class and precedence tier (BRG-001, BRG-002, BRG-003)."""

    FIELD_CLASSES = {
        "plugin_control": {"universal_output_contract", "limits", "fsm_transitions"},
        "topology": {"group_id", "cluster_id", "family_id", "archetype", "target_pattern"},
        "frame_safe": {"page_class", "template", "default_section2_heading", "checklist"},
        "required_resource": {"specialist_rubrics", "deliverables", "resources", "adversarial_evals"},
        "observed_input": {"bound_source_clauses", "quoted_sources", "evidence_tags"},
        "derived_value": {"artifact_id", "token_map", "envelope_sha256"},
    }

    def __init__(
        self,
        workspace_root: Path,
        plugin_root: Path,
        contracts_dir: Path,
        asset_resolver: SharedTemplateAndAssetResolver,
    ) -> None:
        self.workspace_root = workspace_root.resolve()
        self.plugin_root = plugin_root.resolve()
        self.contracts_dir = contracts_dir.resolve()
        self.asset_resolver = asset_resolver

    def resolve(
        self,
        owner_or_group: str,
        page_path: str,
        active_skill_meta: dict[str, Any] | None = None,
        skill_state: str = "EMPTY_FRAME",
        page_class_hint: str = "overview",
        submodule: str = "core",
    ) -> ResolvedNodeContractEnvelope:
        ledger = ContractOriginLedger()
        artifact_id = Path(page_path).stem

        # Infer page class
        page_class = self._infer_page_class(page_path, page_class_hint)

        # Precedence Tier 1: resolved skill body and contract
        if active_skill_meta and skill_state == "ACTIVE":
            contract = active_skill_meta.get("contract", {})
            contract_path = active_skill_meta.get("contract_path", "")
            contract_sha = active_skill_meta.get("contract_sha256", "")
            body_sha = active_skill_meta.get("body_sha256", "")

            # Resolve skill-specific fields from authoritative contract.
            id_prefix = contract.get("id_prefix") or contract.get("fitness_prefix", "SPEC")
            fitness_prefix = contract.get("fitness_prefix", "ARCH-FIT")
            raw_owns = contract.get("owns", [])
            owns = tuple(self._interpolate_str(p, owner_or_group, submodule) for p in raw_owns)
            raw_forbidden = contract.get("forbidden_writes", [])
            forbidden = tuple(self._interpolate_str(p, owner_or_group, submodule) for p in raw_forbidden)

            ledger.record(
                "tree_expansion_contract.deliverables",
                origin="skill_contract",
                origin_path=contract_path,
                sha256=contract_sha,
                asset_class="required_resource",
                identity=owner_or_group,
            )

            # Resolve shared template.
            template_ref = required_template({}, page_class)
            resolved_tpl = self.asset_resolver.resolve(
                template_ref, asset_class="frame_safe", page_class=page_class, ledger=ledger
            )

            core_assurance = {
                "id_prefix": id_prefix,
                "fitness_prefix": fitness_prefix,
                "owns": list(owns),
                "forbidden_writes": list(forbidden),
                "10_section_spine": True,
            }

            specialist_rubrics = contract.get("verification_and_jev_bindings", {})
            specialist_assurance = {
                "dp_rubrics": specialist_rubrics.get("dp_rubrics", ["DP-07"]),
                "evaluations": specialist_rubrics.get("evaluations", []),
                "mechanisms_to_verify": contract.get("profile", {}).get("mechanisms", []),
                "failure_modes_to_reject": contract.get("profile", {}).get("failure_modes", []),
            }

            content_prov = {
                "package_id": active_skill_meta.get("package_id", ""),
                "skill_id": owner_or_group,
                "version": active_skill_meta.get("version", "v12"),
                "manifest_digest": active_skill_meta.get("manifest_digest", ""),
                "contract_digest": contract_sha,
                "body_digest": body_sha,
            }

            return ResolvedNodeContractEnvelope(
                artifact_id=artifact_id,
                page_path=page_path,
                page_class=page_class,
                owner_skill_id=owner_or_group,
                skill_state="ACTIVE",
                capability_state="available",
                execution_mode="skill_body_injected",
                content_provenance=content_prov,
                asset_provenance=[resolved_tpl.to_dict()],
                specialist_contract_available=True,
                missing_required_payload=[],
                core_assurance=core_assurance,
                specialist_assurance=specialist_assurance,
                id_prefix=id_prefix,
                fitness_prefix=fitness_prefix,
                owns=owns,
                forbidden_writes=forbidden,
                slot_checklist=contract.get("slot_checklist", ""),
                origin_map=ledger.to_dict(),
                contract_bound=True,
            )

        # Precedence Tier 2: Discovered Frame Contract (EMPTY_FRAME with contract, body absent)
        if active_skill_meta and skill_state == "EMPTY_FRAME" and active_skill_meta.get("contract"):
            contract = active_skill_meta.get("contract", {})
            contract_path = active_skill_meta.get("contract_path", "")
            contract_sha = active_skill_meta.get("contract_sha256", "")
            body_sha = active_skill_meta.get("body_sha256", "")

            id_prefix = contract.get("id_prefix") or contract.get("fitness_prefix", "SPEC")
            fitness_prefix = contract.get("fitness_prefix", "ARCH-FIT")
            raw_owns = contract.get("owns", [])
            from architect_framework.application.workspace_layout import layout_for  # noqa: PLC0415

            owns = tuple(self._interpolate_str(p, owner_or_group, submodule) for p in raw_owns) or (
                f"{layout_for(self.workspace_root).document_roots[0]}/**",
            )
            raw_forbidden = contract.get("forbidden_writes", [])
            forbidden = tuple(self._interpolate_str(p, owner_or_group, submodule) for p in raw_forbidden) or (
                "paths outside output_root",
                "secrets or credential files",
            )
            slot_checklist = contract.get("slot_checklist", "")

            specialist_rubrics = contract.get("verification_and_jev_bindings", {})
            specialist_assurance = {
                "status": "NOT_CONFIGURED",
                "dp_rubrics": specialist_rubrics.get("dp_rubrics", ["DP-07"]),
                "evaluations": specialist_rubrics.get("evaluations", []),
                "mechanisms_to_verify": contract.get("profile", {}).get("mechanisms", []),
                "failure_modes_to_reject": contract.get("profile", {}).get("failure_modes", []),
            }

            ledger.record(
                "tree_expansion_contract.deliverables",
                origin="frame_skill_contract",
                origin_path=contract_path,
                sha256=contract_sha,
                asset_class="frame_safe",
                identity=owner_or_group,
            )

            template_ref = required_template({}, page_class)
            resolved_tpl = self.asset_resolver.resolve(
                template_ref, asset_class="frame_safe", page_class=page_class, ledger=ledger
            )

            core_assurance = {
                "id_prefix": id_prefix,
                "fitness_prefix": fitness_prefix,
                "owns": list(owns),
                "forbidden_writes": list(forbidden),
                "10_section_spine": True,
            }

            content_prov = {
                "package_id": active_skill_meta.get("package_id", "frame-package"),
                "skill_id": owner_or_group,
                "version": active_skill_meta.get("version", "unknown"),
                "manifest_digest": active_skill_meta.get("manifest_digest", ""),
                "contract_digest": contract_sha,
                "body_digest": body_sha,
            }

            return ResolvedNodeContractEnvelope(
                artifact_id=artifact_id,
                page_path=page_path,
                page_class=page_class,
                owner_skill_id=owner_or_group,
                skill_state="EMPTY_FRAME",
                capability_state="frame_only",
                execution_mode="skeleton_only_empty_body",
                content_provenance=content_prov,
                asset_provenance=[resolved_tpl.to_dict()],
                specialist_contract_available=True,
                missing_required_payload=[f"specialist_body_for_{owner_or_group}"],
                core_assurance=core_assurance,
                specialist_assurance=specialist_assurance,
                id_prefix=id_prefix,
                fitness_prefix=fitness_prefix,
                owns=owns,
                forbidden_writes=forbidden,
                slot_checklist=slot_checklist,
                origin_map=ledger.to_dict(),
                contract_bound=True,
            )

        # Non-active states: REVOKED or EMPTY_FRAME
        is_revoked = skill_state == "REVOKED"
        cap_state = "blocked" if is_revoked else "frame_only"
        st = "REVOKED" if is_revoked else "EMPTY_FRAME"

        # Tier 2 / 3 / 4 fallback
        id_prefix = "SPEC"
        fitness_prefix = "ARCH-FIT"
        from architect_framework.application.workspace_layout import layout_for  # noqa: PLC0415

        owns = (f"{layout_for(self.workspace_root).document_roots[0]}/**",)
        forbidden = ("paths outside output_root", "secrets or credential files")

        template_ref = required_template({}, page_class)
        resolved_tpl = self.asset_resolver.resolve(
            template_ref, asset_class="frame_safe", page_class=page_class, ledger=ledger
        )

        ledger.record(
            "universal_output_contract",
            origin="derived_catalog",
            origin_path="derived_catalog#outputs",
            sha256="",
            asset_class="plugin_control",
            identity="OUT-UNIVERSAL-DEFAULT",
            fallback_used=True,
            fallback_reason="No resolved skill contract; using plugin default.",
        )

        core_assurance = {
            "id_prefix": id_prefix,
            "fitness_prefix": fitness_prefix,
            "owns": list(owns),
            "forbidden_writes": list(forbidden),
            "10_section_spine": True,
        }

        content_prov = {
            "package_id": "plugin-core",
            "skill_id": owner_or_group,
            "version": "unknown",
            "manifest_digest": "",
            "contract_digest": "",
            "body_digest": "",
        }

        return ResolvedNodeContractEnvelope(
            artifact_id=artifact_id,
            page_path=page_path,
            page_class=page_class,
            owner_skill_id=owner_or_group,
            skill_state=st,
            capability_state=cap_state,
            execution_mode="skeleton_only_empty_body",
            content_provenance=content_prov,
            asset_provenance=[resolved_tpl.to_dict()],
            specialist_contract_available=False,
            missing_required_payload=[f"specialist_body_for_{owner_or_group}"] if not is_revoked else ["revoked_skill"],
            core_assurance=core_assurance,
            specialist_assurance={"status": "NOT_CONFIGURED"},
            id_prefix=id_prefix,
            fitness_prefix=fitness_prefix,
            owns=owns,
            forbidden_writes=forbidden,
            slot_checklist="",
            origin_map=ledger.to_dict(),
            contract_bound=True,
        )

    def _infer_page_class(self, path_str: str, hint: str) -> str:
        """Return the declared page_class hint directly without filename substring guessing."""
        return hint or "overview"

    def _interpolate_str(self, s: str, skill_id: str, submodule: str) -> str:
        from architect_framework.application.workspace_layout import layout_for  # noqa: PLC0415

        out_root = layout_for(self.workspace_root).document_roots[0]
        return (
            s.replace("{submodule}", submodule)
            .replace("{skill_id}", skill_id)
            .replace("<output_root>", out_root)
            .replace("{output_root}", out_root)
            .replace("{workspace}", self.workspace_root.as_posix())
        )
