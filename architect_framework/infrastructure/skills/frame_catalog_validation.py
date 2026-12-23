"""Per-frame semantic checks and the frame inspection report."""

from __future__ import annotations

from collections import Counter
from typing import Any

from typing import TYPE_CHECKING

from architect_framework.domain.utils.lazy_import import lazy_module

if TYPE_CHECKING:
    import jsonschema
else:
    jsonschema = lazy_module("jsonschema")

from architect_framework.domain.errors import SchemaError, SecurityError
from architect_framework.infrastructure.skills.frame_catalog_io import (
    FrameDescriptorLoader,
    frame_invalid,
    _safe_relative_reference,
    _safe_write_pattern,
)


class FrameCatalogValidation:
    """Descriptor semantics and inspection; used as a base class of FrameCatalog."""

    def _semantic_checks(self, frame: dict[str, str], descriptors: dict[str, Any]) -> None:
        """Validate kind/layout/path semantics for one already schema-validated descriptor pair."""
        contract = descriptors["skill-contract.yml"]["parsed"]
        skill_id = frame["skill_id"]
        if contract.get("kind") != frame["kind"]:
            raise SecurityError(
                "ERR-SCHEMA-VALIDATION-FAILED",
                f"Frame {skill_id}/skill-contract.yml kind {contract.get('kind')!r} != discovered {frame['kind']!r}",
            )
        for key in ("owns", "forbidden_writes"):
            patterns = contract.get(key, [])
            if isinstance(patterns, (list, tuple)):
                for pattern in patterns:
                    if not _safe_write_pattern(pattern):
                        raise SecurityError(
                            "ERR-UNAUTHORIZED-WRITE",
                            f"Frame {skill_id}/skill-contract.yml has unsafe path in {key}: {pattern}",
                        )
        outputs = contract.get("required_outputs", [])
        if isinstance(outputs, (list, tuple)):
            for output in outputs:
                if isinstance(output, dict) and not _safe_relative_reference(output.get("path")):
                    raise SecurityError(
                        "ERR-UNAUTHORIZED-WRITE",
                        f"Frame {skill_id}/skill-contract.yml has unsafe required_outputs path: {output.get('path')!r}",
                    )
        if frame["kind"] == "task":
            return  # a task leaf has the contract only: its pages come from required_outputs (S10.1)
        template = descriptors["workspace-template.yml"]["parsed"]
        declared_skill = template.get("skill")
        if declared_skill is not None and declared_skill != skill_id:
            raise SecurityError(
                "ERR-SCHEMA-VALIDATION-FAILED",
                f"Frame {skill_id}/workspace-template.yml identity mismatch: declared {declared_skill!r}",
            )
        owns_root = str(template.get("owns_root") or "")
        if not _safe_relative_reference(owns_root):
            raise SecurityError(
                "ERR-UNAUTHORIZED-WRITE",
                f"Frame {skill_id}/workspace-template.yml has unsafe owns_root: {owns_root!r}",
            )
        slots = template.get("slots")
        if not isinstance(slots, list) or not slots:
            raise SecurityError(
                "ERR-SCHEMA-VALIDATION-FAILED",
                f"Domain frame {skill_id} must declare at least one workspace slot",
            )
        for section in ("slots", "output_modules"):
            entries = template.get(section)
            if section == "output_modules" and entries is None:
                continue
            if not isinstance(entries, list):
                raise SecurityError("ERR-SCHEMA-VALIDATION-FAILED", f"Frame {skill_id} {section} must be a list")
            for slot in entries:
                if not isinstance(slot, dict):
                    raise SecurityError("ERR-SCHEMA-VALIDATION-FAILED", f"Frame {skill_id} contains a non-mapping entry in {section}")
                if "path" in slot and not _safe_relative_reference(slot.get("path")):
                    raise SecurityError(
                        "ERR-UNAUTHORIZED-WRITE",
                        f"Frame {skill_id}/workspace-template.yml has unsafe {section} path: {slot.get('path')!r}",
                    )
                self._check_when(frame, slot)
                if "template" in slot and not _safe_relative_reference(slot.get("template")):
                    raise SecurityError(
                        "ERR-UNAUTHORIZED-WRITE",
                        f"Frame {skill_id}/workspace-template.yml has unsafe {section} template reference: {slot.get('template')!r}",
                    )

    @staticmethod
    def _check_when(frame: dict[str, str], slot: dict[str, Any], allowed: Any = None) -> None:
        """A `when` that the condition grammar cannot parse (or violates `allowed`) rejects the leaf (S10.3)."""
        from architect_framework.domain.conditions import (  # noqa: PLC0415  # justified: the one grammar owner
            ConditionError,
            condition_evidence_kinds,
            validate_condition_against,
        )

        text = slot.get("when")
        if text is None:
            return
        try:
            if allowed is not None:
                validate_condition_against(str(text), allowed)
            else:
                condition_evidence_kinds(str(text))
        except ConditionError as exc:
            raise frame_invalid(f"{frame['rel_path']}/workspace-template.yml", f"`when` cannot be parsed: {exc}", "when") from exc

    def inspect_frames(self) -> dict[str, Any]:
        """Validate every discovered leaf independently and return scoped counts/diagnostics.

        Leaf-level defects never raise: they are classified as ``invalid`` (missing/parse/
        schema/identity/layout failure) or ``quarantined`` (unauthorized/unsafe leaf contents)
        so unrelated frames remain usable. Unsafe policy/roots/symlinked roots and shared-tree
        tampering still fail closed by raising ``SecurityError``/``SchemaError``.
        """
        allowed: set[str] = set()
        frames = self.enumerate_leaf_frames()
        entries: list[dict[str, Any]] = []
        for frame in frames:
            folder = self.exported_skills_dir / frame["rel_path"]
            diagnostics: list[dict[str, str]] = []
            descriptors: dict[str, Any] = {}
            state = "valid"
            quarantine_reason = self._quarantine_reason(folder, allowed)
            if quarantine_reason:
                state = "quarantined"
                diagnostics.append(self._diagnostic(frame, "leaf", "ERR-UNAUTHORIZED-WRITE", quarantine_reason))
            else:
                try:
                    descriptors = FrameDescriptorLoader(folder, getattr(self, "plugin_root", None)).load_descriptors()
                    self._semantic_checks(frame, descriptors)
                except (SecurityError, SchemaError) as exc:
                    state = "invalid"
                    descriptor = self._descriptor_hint(exc)
                    diagnostics.append(
                        self._diagnostic(
                            frame,
                            descriptor,
                            getattr(exc, "code", "ERR-SCHEMA-VALIDATION-FAILED"),
                            getattr(exc, "message", str(exc)),
                        )
                    )
            entries.append(
                {
                    "skill_id": frame["skill_id"],
                    "kind": frame["kind"],
                    "group_id": frame["group_id"],
                    "rel_path": frame["rel_path"],
                    "state": state,
                    "descriptors": descriptors,
                    "diagnostics": diagnostics,
                }
            )

        # Duplicate identities are an explicit conflict: no entry is chosen arbitrarily.
        identity_counts = Counter((entry["kind"], entry["skill_id"]) for entry in entries)
        for entry in entries:
            count = identity_counts[(entry["kind"], entry["skill_id"])]
            if count > 1:
                entry["state"] = "invalid"
                entry["diagnostics"].append(
                    self._diagnostic(
                        entry,
                        "leaf",
                        "ERR-SCHEMA-VALIDATION-FAILED",
                        f"duplicate frame identity {entry['kind']}/{entry['skill_id']} appears {count} times; no entry is chosen",
                    )
                )

        counts = {
            "discovered": len(entries),
            "valid": sum(1 for entry in entries if entry["state"] == "valid"),
            "invalid": sum(1 for entry in entries if entry["state"] == "invalid"),
            "quarantined": sum(1 for entry in entries if entry["state"] == "quarantined"),
        }
        diagnostics = [item for entry in entries for item in entry["diagnostics"]]
        return {"counts": counts, "frames": entries, "diagnostics": diagnostics, **counts}
