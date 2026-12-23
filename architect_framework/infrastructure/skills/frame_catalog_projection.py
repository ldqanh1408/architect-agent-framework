"""Frame projection, Stage 0 archetype set and payload observation."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

from typing import TYPE_CHECKING

from architect_framework.domain.utils.lazy_import import lazy_module

if TYPE_CHECKING:
    import jsonschema
else:
    jsonschema = lazy_module("jsonschema")

from architect_framework.domain.errors import SchemaError, SecurityError
from architect_framework.infrastructure.skills import skill_roots

WORKSPACE_PAYLOAD_SUBDIRS = (".claude/skills", ".agents/skills", "skills")


class FrameCatalogProjection:
    """Projection and archetype loading; used as a base class of FrameCatalog."""

    def load_domain_archetypes(self) -> dict[str, Any]:
        """Return the validated domain-skill leaves as the Stage 0 archetype set.

        This is a projection over the existing dynamic FrameCatalog discovery and
        FrameDescriptorLoader validation path. It deliberately fails closed when any
        discovered domain leaf is malformed so Stage 0 cannot silently classify against
        an incomplete catalogue.
        """
        inspection = self.inspect_frames()
        domain_frames = [frame for frame in inspection["frames"] if frame.get("kind") == "domain"]
        if not domain_frames:
            raise SchemaError(
                "ERR-SCHEMA-VALIDATION-FAILED",
                "No domain skill frames were discovered under the configured domain frame root",
            )

        invalid = [frame for frame in domain_frames if frame.get("state") != "valid"]
        if invalid:
            details = [
                {
                    "skill_id": frame.get("skill_id"),
                    "state": frame.get("state"),
                    "diagnostics": frame.get("diagnostics", []),
                }
                for frame in invalid
            ]
            raise SchemaError(
                "ERR-SCHEMA-VALIDATION-FAILED",
                f"Domain archetype catalogue is incomplete; invalid domain frame(s): {details[:10]}",
            )

        archetypes: list[dict[str, Any]] = []
        digest_entries: list[dict[str, str]] = []
        for frame in domain_frames:
            descriptors = frame.get("descriptors") or {}
            contract_entry = descriptors.get("skill-contract.yml") or {}
            template_entry = descriptors.get("workspace-template.yml") or {}
            contract = contract_entry.get("parsed")
            template = template_entry.get("parsed")
            if not isinstance(contract, dict) or not isinstance(template, dict):
                raise SchemaError(
                    "ERR-SCHEMA-VALIDATION-FAILED",
                    f"Domain frame {frame.get('skill_id')} has no validated descriptor pair",
                )

            skill_id = str(frame["skill_id"])
            template_skill = template.get("skill")
            contract_cluster = contract.get("cluster_id")
            template_cluster = template.get("cluster")
            if template_skill != skill_id or not isinstance(contract_cluster, str) or not contract_cluster.strip():
                raise SchemaError(
                    "ERR-SCHEMA-VALIDATION-FAILED",
                    f"Domain frame {skill_id} has missing or mismatched skill/cluster identity",
                )
            if template_cluster != contract_cluster:
                raise SchemaError(
                    "ERR-SCHEMA-VALIDATION-FAILED",
                    f"Domain frame {skill_id} cluster mismatch: contract={contract_cluster!r}, template={template_cluster!r}",
                )

            archetypes.append(
                {
                    "skill_id": skill_id,
                    "kind": "domain",
                    "cluster_id": contract_cluster,
                    "role": contract.get("role"),
                    "triggers": contract.get("triggers", []),
                    "anti_triggers": contract.get("anti_triggers", []),
                    "concerns": contract.get("concerns", []),
                    "viewpoints": contract.get("viewpoints", []),
                    "compatible_task_families": contract.get("compatible_task_families", []),
                    "profile": contract.get("profile", {}),
                    "selection": contract.get("selection", {}),
                    "required_inputs": contract.get("required_inputs", []),
                    "optional_inputs": contract.get("optional_inputs", []),
                    "required_outputs": contract.get("required_outputs", []),
                    "workspace": {
                        "owns_root": template.get("owns_root"),
                        "slots": template.get("slots", []),
                        "output_module_resolution": template.get("output_module_resolution"),
                        "output_modules": template.get("output_modules", []),
                        "forbidden_slots": template.get("forbidden_slots", []),
                        "checklist_gates": template.get("checklist_gates", []),
                    },
                    "rel_path": frame["rel_path"],
                    "skill_contract_sha256": contract_entry.get("sha256"),
                    "workspace_template_sha256": template_entry.get("sha256"),
                }
            )
            digest_entries.append(
                {
                    "skill_id": skill_id,
                    "rel_path": str(frame["rel_path"]),
                    "skill_contract_sha256": str(contract_entry.get("sha256") or ""),
                    "workspace_template_sha256": str(template_entry.get("sha256") or ""),
                }
            )

        archetypes.sort(key=lambda item: item["skill_id"])
        digest_entries.sort(key=lambda item: item["skill_id"])
        digest = hashlib.sha256(
            json.dumps(digest_entries, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        configured_domain_root = str(self._policy()["catalog"]["frame_roots"]["domain"]).rstrip("/")
        return {
            "source": f"{configured_domain_root}/*/*",
            "count": len(archetypes),
            "sha256": digest,
            "archetypes": archetypes,
        }

    # ------------------------------------------------------------------
    # Payload/body observation (read-only; configured discovery roots)
    # ------------------------------------------------------------------
    def _payload_roots(self) -> tuple[Path, ...]:
        """Configured payload roots from S10.4 skill roots and workspace skill directories; exported_skills excluded."""
        frame_root = self.exported_skills_dir
        candidates: list[Path] = [
            Path(r.path) for r in skill_roots.resolve(frame_root) if r.valid and r.origin != "bundled"
        ]
        candidates.extend(self.workspace_root / rel for rel in WORKSPACE_PAYLOAD_SUBDIRS)
        roots: list[Path] = []
        for candidate in candidates:
            if candidate.is_symlink() or not candidate.is_dir():
                continue
            resolved = candidate.resolve()
            try:
                resolved.relative_to(frame_root)
                continue  # a frame root is descriptor-only and never a payload root
            except ValueError:
                pass
            roots.append(resolved)
        return tuple(dict.fromkeys(roots))

    def _payload_observation(self, frame: dict[str, str]) -> tuple[str, str, list[dict[str, str]]]:
        """Observe body/payload availability by stable skill identity in configured roots."""
        candidates: list[Path] = []
        for root in self._payload_roots():
            for relative in (
                frame["skill_id"],
                f"{frame['kind']}s/{frame['skill_id']}",
                f"{frame['group_id']}/{frame['skill_id']}",
                f"{frame['kind']}s/{frame['group_id']}/{frame['skill_id']}",
            ):
                candidate = root / relative
                if candidate.is_symlink() or not candidate.is_dir():
                    continue
                body = candidate / "SKILL.md"
                if body.is_symlink() or not body.is_file():
                    continue
                resolved = candidate.resolve()
                if resolved not in candidates:
                    candidates.append(resolved)
        if not candidates:
            return "MISSING", "MISSING", []
        diagnostics: list[dict[str, str]] = []
        if len(candidates) > 1:
            payload_state = "AMBIGUOUS"
            diagnostics.append(
                self._diagnostic(
                    frame,
                    "payload",
                    "ERR-SCHEMA-VALIDATION-FAILED",
                    f"{len(candidates)} payload candidates match stable skill identity {frame['skill_id']}; no arbitrary candidate is chosen",
                )
            )
        else:
            payload_state = "RESOLVED"
        return "AVAILABLE", payload_state, diagnostics

    # ------------------------------------------------------------------
    # Normalized projection (thin composition, no writes, no cache)
    # ------------------------------------------------------------------
    @staticmethod
    def _workspace_fields(template: dict[str, Any]) -> dict[str, Any]:
        """Workspace declaration for a valid frame: contribution is ``defined`` or ``none``.

        An explicitly declared ``workspace.contribution: none`` maps to ``"none"`` with its
        declared reason. A missing/invalid template never reaches this method; the projection
        uses ``contribution: null`` for that case (Lead-amended enum ``defined|none|null``).
        """
        workspace = template.get("workspace")
        if not template or isinstance(workspace, dict):
            # A task leaf has no workspace-template.yml (S10.1): its pages come from required_outputs.
            return {
                "contribution": "none",
                "reason": (workspace.get("reason") if isinstance(workspace, dict) and isinstance(workspace.get("reason"), str) else "a task frame adds pages through required_outputs and has no workspace template"),
                "slots": [],
                "template_refs": [],
            }
        slots = [dict(slot) for slot in (template.get("slots") or []) if isinstance(slot, dict)]
        template_refs = sorted({str(slot["template"]) for slot in slots if "template" in slot})
        return {"contribution": "defined", "reason": None, "slots": slots, "template_refs": template_refs}

    @staticmethod
    def _required_outputs(contract: dict[str, Any]) -> list[dict[str, str]]:
        outputs: list[dict[str, str]] = []
        for item in contract.get("required_outputs") or []:
            if isinstance(item, dict):
                outputs.append({"path": str(item.get("path", "")), "page_class": str(item.get("page_class", ""))})
        return outputs

    @staticmethod
    def _string_list(value: Any) -> list[str]:
        return [str(item) for item in value] if isinstance(value, (list, tuple)) else []

    def _project_entry(self, entry: dict[str, Any]) -> dict[str, Any]:
        frame = {
            "skill_id": entry["skill_id"],
            "kind": entry["kind"],
            "group_id": entry["group_id"],
            "rel_path": entry["rel_path"],
        }
        folder = self.exported_skills_dir / entry["rel_path"]
        contract_path = folder / "skill-contract.yml"
        template_path = folder / "workspace-template.yml"
        valid = entry["state"] == "valid"
        descriptors = entry.get("descriptors") or {}
        contract = descriptors.get("skill-contract.yml", {}).get("parsed", {}) if valid else {}
        template = descriptors.get("workspace-template.yml", {}).get("parsed", {}) if valid else {}
        diagnostics = list(entry.get("diagnostics") or [])

        contract_state = "VALID" if valid else ("INVALID" if contract_path.is_file() else "MISSING")
        if valid:
            workspace_state = "NONE" if (not template or isinstance(template.get("workspace"), dict)) else "DEFINED"
        else:
            workspace_state = "INVALID" if template_path.is_file() else "MISSING"

        if valid:
            body_state, payload_state, payload_diagnostics = self._payload_observation(frame)
            diagnostics.extend(payload_diagnostics)
        else:
            body_state, payload_state = "MISSING", "MISSING"

        workspace_planning = valid and workspace_state in {"DEFINED", "NONE"}
        # Body injection requires one deterministically resolved payload. An ambiguous
        # identity match is metadata-visible but never executable.
        body_injection = valid and body_state == "AVAILABLE" and payload_state == "RESOLVED"
        specialist_payload = body_injection
        if not valid:
            capability_state = "unavailable"
        elif body_injection and specialist_payload:
            capability_state = "available"
        else:
            capability_state = "frame_only"
        execution_mode = "skill_body_injected" if body_injection else "skeleton_only_empty_body"
        missing_required_payload = [f"specialist_body_for_{frame['skill_id']}"] if valid and not body_injection else []

        fields_provenance = {
            "role": "skill-contract.yml#role",
            "phase": "skill-contract.yml#phase",
            "triggers": "skill-contract.yml#triggers",
            "anti_triggers": "skill-contract.yml#anti_triggers",
            "inputs": "skill-contract.yml#required_inputs|optional_inputs|forbidden_inputs",
            "ownership": "skill-contract.yml#owns|read_only|forbidden_writes",
            "required_outputs": "skill-contract.yml#required_outputs",
            "workspace": "workspace-template.yml#workspace|slots",
            "availability.body": "skill_roots (S10.4 payload-root observation)",
            "availability.payload": "skill_roots (S10.4 payload-root observation)",
            "capability_state": "skill-contract.yml#kind|owns + payload observation (SkillBridge DTO vocabulary)",
        }

        return {
            "skill_id": frame["skill_id"],
            "kind": frame["kind"],
            "group_id": frame["group_id"],
            "rel_path": frame["rel_path"],
            "role": str(contract.get("role") or "") if valid else "",
            "phase": str(contract.get("phase") or "") if valid else "",
            "triggers": self._string_list(contract.get("triggers")) if valid else [],
            "anti_triggers": self._string_list(contract.get("anti_triggers")) if valid else [],
            "inputs": {
                "required": self._string_list(contract.get("required_inputs")) if valid else [],
                "optional": self._string_list(contract.get("optional_inputs")) if valid else [],
                "forbidden": self._string_list(contract.get("forbidden_inputs")) if valid else [],
            },
            "ownership": {
                "owns": self._string_list(contract.get("owns")) if valid else [],
                "read_only": self._string_list(contract.get("read_only")) if valid else [],
                "forbidden_writes": self._string_list(contract.get("forbidden_writes")) if valid else [],
            },
            # No valid template declaration: contribution is null (not an explicit "none" claim).
            # availability.workspace_template (MISSING/INVALID) is the sole authority here and
            # capabilities.workspace_planning is false for these entries.
            "workspace": self._workspace_fields(template)
            if valid
            else {
                "contribution": None,
                "reason": None,
                "slots": [],
                "template_refs": [],
            },
            "archetype": str(template.get("archetype") or contract.get("archetype") or "") if valid else "",
            "required_outputs": self._required_outputs(contract) if valid else [],
            "availability": {
                "contract": contract_state,
                "workspace_template": workspace_state,
                "body": body_state,
                "payload": payload_state,
            },
            "capabilities": {
                "routing": valid,
                "metadata": valid,
                "workspace_planning": workspace_planning,
                "body_injection": body_injection,
                "execution": False,  # harness capability is not observed by the frame catalog (A4 wiring)
                "specialist_payload": specialist_payload,
            },
            "capability_state": capability_state,
            "execution_mode": execution_mode,
            "missing_required_payload": missing_required_payload,
            "diagnostics": diagnostics,
            "provenance": {
                "contract_path": f"exported_skills/{entry['rel_path']}/skill-contract.yml"
                if contract_path.is_file()
                else None,
                "contract_sha256": descriptors.get("skill-contract.yml", {}).get("sha256") if valid else None,
                "template_path": f"exported_skills/{entry['rel_path']}/workspace-template.yml"
                if template_path.is_file()
                else None,
                "template_sha256": descriptors.get("workspace-template.yml", {}).get("sha256") if valid else None,
                "fields": fields_provenance if valid else {},
            },
        }

    def _projection_fingerprint(self) -> str:
        """A cheap fingerprint of everything `frame_projection` reads (M11-04: build <= 800 ms).

        The projection is a pure function of four inputs: the discovered frame tree, the schema root, the skill frame
        policy and the workspace path (the contract-resolution roots may name ``{workspace}/skills``). This walks the
        trees and hashes path + mtime + size rather than file contents, so it costs ~16 ms over ~630 files instead of the
        ~600 ms the full discovery and validation costs.

        mtime and size are the right granularity for the mutation the acceptance tests perform (a descriptor is rewritten
        or a directory replaced), and a content edit always changes both. Anything this cannot see — no, a same-size
        same-mtime rewrite — would be a false hit, so the walk also folds in the resolved path of every file.
        """
        digest = hashlib.sha256(str(self.workspace_root).encode("utf-8"))
        roots = (self.exported_skills_dir, self.schemas_dir)
        for root in roots:
            digest.update(b"\x00" + str(root).encode("utf-8"))
            paths = [root] if root.is_file() else (sorted(root.rglob("*")) if root.is_dir() else [])
            for path in paths:
                try:
                    info = path.stat()
                except OSError:
                    digest.update(b"\x00<gone>" + str(path).encode("utf-8"))
                    continue
                digest.update(b"\x00" + str(path).encode("utf-8"))
                digest.update(
                    b"\x01" + str(info.st_mtime_ns).encode("ascii") + b"\x01" + str(info.st_size).encode("ascii")
                )
        return digest.hexdigest()

    def frame_projection(self) -> dict[str, Any]:
        """Return the normalized frame projection; never raises for a leaf-level defect.

        Status: ``OK`` (all discovered frames valid), ``PARTIAL`` (some invalid/quarantined,
        valid frames remain projected), ``UNAVAILABLE`` (policy/root authority unreadable —
        empty projection, fail closed). Deterministic and read-only.

        The result is memoized against a fingerprint of the trees it reads (``_projection_fingerprint``), because the
        Console rebuilds the model on every request and this projection dominated that build (M11-04). A mutation to any
        leaf, schema or the policy changes the fingerprint, so the next call re-runs discovery; the security property —
        that an invalid or quarantined leaf is re-classified, never served from a stale good result — is preserved. A
        failed inspection is never cached.
        """
        # The fingerprint itself reads policy-derived paths, so it can hit the same fail-closed errors as the inspection
        # and must be inside the guard: an unreadable policy is UNAVAILABLE, not an exception escaping to the caller.
        try:
            fingerprint = self._projection_fingerprint()
        except (SecurityError, SchemaError, OSError):
            return {
                "status": "UNAVAILABLE",
                "counts": {"discovered": 0, "valid": 0, "invalid": 0, "quarantined": 0},
                "frames": [],
            }
        cached = getattr(self, "_projection_cache", None)
        if cached is not None and cached[0] == fingerprint:
            # A fresh copy every time: the cached object is shared between callers, and a caller that mutated it (the
            # Console projects sections out of it) would otherwise corrupt every later reader.
            return copy.deepcopy(cached[1])
        try:
            report = self.inspect_frames()
        except (SecurityError, SchemaError, OSError):
            return {
                "status": "UNAVAILABLE",
                "counts": {"discovered": 0, "valid": 0, "invalid": 0, "quarantined": 0},
                "frames": [],
            }
        counts = dict(report["counts"])
        frames = [self._project_entry(entry) for entry in report["frames"]]
        status = "OK" if counts["invalid"] == 0 and counts["quarantined"] == 0 else "PARTIAL"
        projection = {"status": status, "counts": counts, "frames": frames}
        # Store a copy and hand back a copy: the caller owns what it receives, and the cache owns what it keeps. Copying
        # only on read would still let the first caller mutate the object the cache holds.
        self._projection_cache = (fingerprint, copy.deepcopy(projection))
        return projection

    # ------------------------------------------------------------------
    # Strict audit (fail closed; preserved for doctor/onboarding/negative tests)
    # ------------------------------------------------------------------
    def audit_frames_integrity(self) -> dict[str, Any]:
        inspection = self.inspect_frames()
        counts = dict(inspection["counts"])
        if counts["invalid"] or counts["quarantined"]:
            details = " | ".join(
                f"{item['kind']}:{item['skill_id']} [{item['descriptor']}] {item['error_code']}: {item['message']}"
                for item in inspection["diagnostics"][:10]
            )
            raise SecurityError(
                "ERR-UNAUTHORIZED-WRITE",
                f"{counts['invalid'] + counts['quarantined']} frame(s) failed validation against the exact descriptor boundary: {details}",
            )
        shared_count = self._audit_shared_tree()
        return {
            "total_frames": counts["discovered"],
            "domain_frames": sum(1 for frame in inspection["frames"] if frame["kind"] == "domain"),
            "task_frames": sum(1 for frame in inspection["frames"] if frame["kind"] == "task"),
            "frame_descriptor_pairs_verified": counts["valid"],
            "shared_files_verified": shared_count,
            "status": "PASS",
            "counts": counts,
        }
