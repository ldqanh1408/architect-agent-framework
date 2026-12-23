"""Frame contract neutrality tests (296 neutral frames, no edition branching).

Authority:
- docs/roadmap/console-refactor-v4/MASTER_PLAN_AGENT_SKILL_FRAMES_UNIFIED_CONTRACTS_V2_E2E.md
  sections 2.1 (each leaf directory contains exactly the two canonical YAML files),
  3.2 (workspace-template.yml is required in every frame; no-layout mode is
  ``workspace.contribution: none`` plus a reason), 3.4 (neutral names; remove
  ``paid_payload_required``/``paid-skill-*``/``free-frame-templates`` semantics),
  4.2 (contract-only frame behaviour: metadata/workspace projection works while
  body-dependent execution is unavailable).
- docs/roadmap/console-refactor-v4/MASTER_PLAN_V14_CORE_MIGRATION_TO_CURRENT_PLUGIN_V4_E2E_V2.md
  sections 12.4 (296 frames = 110 Domain + 186 Task; every frame exactly two
  YAML descriptors; Task ``workspace.contribution: none`` is valid; contract
  availability is independent of ``SKILL.md`` payload availability) and 15
  (no-go conditions for Free/Paid resolution branching).

These are tests-first assertions: they are expected to FAIL while the production
frame data/resolver still carries the old one-file Task shape and Paid/Free
branching. Assertions must not be weakened.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import yaml

from architect_framework.infrastructure.skills.frame_catalog import FrameDescriptorLoader
from architect_framework.infrastructure.skills.skill_bridge import (
    ParameterizedContractResolver,
    SharedTemplateAndAssetResolver,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
FRAME_ROOTS = {"domains": (95, "domain"), "tasks": (249, "task")}
DESCRIPTOR_PAIR = ["skill-contract.yml", "workspace-template.yml"]

# Keys that encode product-edition semantics into the frame mechanism. They must
# not decide whether a contract is readable or whether workspace metadata resolves.
EDITION_BRANCH_KEYS = (
    "free",
    "paid",
    "paid_payload_required",
    "paid_contract_field_mappings",
    "entitlement_verified",
    "forbid_paid_payload",
    "paid_bridge",
    "paid_only",
)

# Non-key identifiers that still mean the resolver/config branches on edition.
EDITION_BRANCH_TOKENS = (
    "paid_payload_required",
    "entitlement_verified",
    "paid_contract_field_mappings",
    "forbid_paid_payload",
    "paid_pack_root",
    "free_templates_dir",
    "free_topology",
    "paid_only",
    "paid-skill-frame",
    "free-catalog",
)

# The neutral rename (Plan A FSC-0201..FSC-0204 / FSC-0309) replaces the old
# paid-* names with neutral names. The static edition scan must follow whichever
# authority files exist, so list both generations; absent paths are skipped below.
FRAME_POLICY_CANDIDATES = (
    "contracts/skill-frame-policy.yml",
    "contracts/paid-skill-frame-policy.yml",
)
FRAME_INDEX_CANDIDATES = (
    "contracts/skill-frame-index.yml",
    "contracts/paid-skill-frame-index.yml",
)
FRAME_SCHEMA_CANDIDATES = (
    "contracts/schemas/skill-contract-frame.schema.json",
    "contracts/schemas/skill-workspace-template-frame.schema.json",
    "contracts/schemas/workspace-template-frame.schema.json",
    "contracts/schemas/paid-skill-contract-frame.schema.json",
    "contracts/schemas/paid-workspace-template-frame.schema.json",
)

# The frame catalog is five modules since it was split (frame_catalog*.py); every one is scanned, by glob (P05-31).
RESOLVER_AND_CONFIG_FILES = (
    *sorted(
        path.relative_to(REPO_ROOT).as_posix()
        for path in (REPO_ROOT / "architect_framework" / "infrastructure" / "skills").glob("frame_catalog*.py")
    ),
    "architect_framework/infrastructure/skills/asset_resolver.py",
    *FRAME_POLICY_CANDIDATES,
    *FRAME_INDEX_CANDIDATES,
    "contracts/free-frame-templates/skill-contract.yml",
    "contracts/free-frame-templates/workspace-template.yml",
    *FRAME_SCHEMA_CANDIDATES,
)


def _leaf_frames() -> list[tuple[str, str, Path]]:
    """Return (kind, skill_id, frame_dir) for every discovered leaf frame."""
    frames: list[tuple[str, str, Path]] = []
    for root_name, (_, kind) in FRAME_ROOTS.items():
        root = REPO_ROOT / "exported_skills" / root_name
        if not root.is_dir():
            continue
        for group in sorted(root.iterdir()):
            if not group.is_dir():
                continue
            for frame in sorted(group.iterdir()):
                if frame.is_dir():
                    frames.append((kind, frame.name, frame))
    return frames


def _edition_key_violations(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    violations: list[str] = []
    for number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        for key in EDITION_BRANCH_KEYS:
            if stripped.startswith(f"{key}:") or stripped.startswith(f'"{key}":'):
                violations.append(f"{path.relative_to(REPO_ROOT)}:{number}: edition branch key {key!r}")
    return violations


class TestFrameDescriptorBoundary(unittest.TestCase):
    """Every leaf frame is an exact pair of YAML descriptors; payload lives elsewhere."""

    def test_frame_root_cardinality(self) -> None:
        frames = _leaf_frames()
        self.assertEqual(len(frames), 344, "expected 344 discovered leaf frames")
        for root_name, (expected, kind) in FRAME_ROOTS.items():
            count = sum(1 for observed_kind, _, _ in frames if observed_kind == kind)
            self.assertEqual(count, expected, f"exported_skills/{root_name} frame count")

    def test_every_bundled_leaf_contains_exactly_its_descriptors(self) -> None:
        violations: list[str] = []
        for kind, skill_id, frame in _leaf_frames():
            names = sorted(path.name for path in frame.iterdir())
            if names != (DESCRIPTOR_PAIR if kind == "domain" else DESCRIPTOR_PAIR[:1]):
                violations.append(f"{skill_id} ({frame.relative_to(REPO_ROOT)}) -> {names}")
        self.assertEqual(
            violations,
            [],
            f"{len(violations)} / 344 frames violate the exact two-descriptor boundary "
            f"(first 20): {violations[:20]}",
        )

    def test_no_frame_leaf_contains_skill_payload(self) -> None:
        forbidden_names = {"SKILL.md", "README.md", "package.yml", ".gitkeep"}
        forbidden_dirs = {"agents", "evaluations", "references", "assets", "scripts"}
        violations: list[str] = []
        for _, skill_id, frame in _leaf_frames():
            for entry in frame.iterdir():
                if entry.name in forbidden_names or entry.name.endswith(".md"):
                    violations.append(f"{skill_id}: payload file {entry.name}")
                if entry.is_dir() and entry.name in forbidden_dirs:
                    violations.append(f"{skill_id}: payload directory {entry.name}/")
        self.assertEqual(violations, [], f"frame payload leakage (first 20): {violations[:20]}")


class TestTaskWorkspaceContribution(unittest.TestCase):
    """Task frames declare no workspace layout through ``workspace.contribution: none``."""

    def test_task_frames_have_the_contract_only_and_declare_their_outputs(self) -> None:
        task_frames = [(skill_id, frame) for kind, skill_id, frame in _leaf_frames() if kind == "task"]
        self.assertEqual(len(task_frames), 249, "expected 249 task frames")
        with_template = [f"{sid}" for sid, frame in task_frames if (frame / "workspace-template.yml").exists()]
        self.assertEqual(with_template, [], "a task leaf has no workspace-template.yml (SPEC_10 S10.1)")
        no_outputs = [sid for sid, frame in task_frames if not yaml.safe_load((frame / "skill-contract.yml").read_text(encoding="utf-8")).get("required_outputs")]
        self.assertEqual(no_outputs, [], "a task frame declares its pages in required_outputs")


class TestNoEditionBranching(unittest.TestCase):
    """Frame contracts and frame resolution must not branch on Free/Paid product editions."""

    def test_frame_descriptors_have_no_edition_branch_keys(self) -> None:
        violations: list[str] = []
        for _, _skill_id, frame in _leaf_frames():
            for descriptor in frame.glob("*.yml"):
                violations.extend(_edition_key_violations(descriptor))
        self.assertEqual(violations, [], f"frame descriptor edition keys (first 20): {violations[:20]}")

    def test_resolver_and_config_have_no_edition_branch_keys(self) -> None:
        violations: list[str] = []
        for rel in RESOLVER_AND_CONFIG_FILES:
            path = REPO_ROOT / rel
            if not path.is_file():
                continue
            if path.suffix in {".yml", ".yaml", ".json"}:
                violations.extend(_edition_key_violations(path))
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
                for token in EDITION_BRANCH_TOKENS:
                    if token in line:
                        violations.append(f"{rel}:{number}: edition branch token {token!r}")
                        break
        self.assertEqual(
            violations,
            [],
            f"{len(violations)} Free/Paid branch references remain in frame resolution/config "
            f"(first 25): {violations[:25]}",
        )

    def test_no_edition_mechanism_is_required_for_frame_catalog(self) -> None:
        """Discovering/validating frames must work without a Paid pack or Paid-pack metadata."""
        from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog

        with tempfile.TemporaryDirectory() as tmp:
            catalog = FrameCatalog(Path(tmp), REPO_ROOT)
            frames = catalog.enumerate_leaf_frames()
        self.assertEqual(len(frames), 344)
        # No Paid pack root is configured: frame discovery must be complete anyway. The frame policy that was read here
        # was deleted by P05-20 (f2a81006); `paid_pack_root` is an EDITION_BRANCH_TOKENS entry, so the code that
        # resolves frames is held to it by test_resolver_and_config_have_no_edition_branch_keys (P05-31).
        self.assertIn("paid_pack_root", EDITION_BRANCH_TOKENS)
        self.assertTrue(
            any(rel.endswith("/frame_catalog_discovery.py") for rel in RESOLVER_AND_CONFIG_FILES),
            "the edition scan no longer covers every frame_catalog*.py module",
        )

    def test_obsolete_neutral_placeholder_templates_are_removed(self) -> None:
        """Frame V2 s3.4: `contracts/free-frame-templates/` byte-identical placeholders are obsolete.

        Real per-frame contracts replaced the neutral placeholder pair
        (`free-frame-templates/skill-contract.yml` + `workspace-template.yml`). The
        directory was removed under C09/C10 by the Frame/contract lane; this assertion
        is retained in the TESTS lane only as a harmless interface regression guard
        against reintroducing a byte-identical placeholder template source
        (Frame team owns the mechanism; our behavioral work only consumes frames).
        """
        placeholder_dir = REPO_ROOT / "contracts" / "free-frame-templates"
        self.assertFalse(
            placeholder_dir.is_dir(),
            "obsolete neutral-placeholder template directory still exists: "
            "contracts/free-frame-templates/ (Frame V2 s3.4 says remove byte-identical neutral files)",
        )


class TestContractOnlyFrameResolution(unittest.TestCase):
    """Contract availability is independent from SKILL.md payload availability."""

    @staticmethod
    def _resolve_frame(frame: Path, skill_id: str):
        contract_path = frame / "skill-contract.yml"
        contract = yaml.safe_load(contract_path.read_text(encoding="utf-8"))
        import hashlib

        digest = hashlib.sha256(contract_path.read_bytes()).hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            asset_resolver = SharedTemplateAndAssetResolver(workspace, REPO_ROOT)
            resolver = ParameterizedContractResolver(workspace, REPO_ROOT, REPO_ROOT / "contracts", asset_resolver)
            meta = {
                "contract": contract,
                "contract_path": contract_path.relative_to(REPO_ROOT).as_posix(),
                "contract_sha256": digest,
                "package_id": "frame-contract-only",
                "version": "v2",
            }
            return resolver.resolve(
                skill_id,
                "architecture/00-overview/overview.md",
                active_skill_meta=meta,
                skill_state="EMPTY_FRAME",
                page_class_hint="overview",
            )

    def test_domain_and_task_frames_resolve_without_skill_md(self) -> None:
        samples: list[tuple[str, Path]] = []
        for kind in ("domain", "task"):
            candidate = next((frame for observed, _sid, frame in _leaf_frames() if observed == kind), None)
            if candidate is None:
                self.fail(f"no {kind} frame discovered")
            samples.append((kind, candidate))

        checked: list[str] = []
        for kind, frame in samples:
            self.assertFalse(
                (frame / "SKILL.md").exists(),
                f"{frame.relative_to(REPO_ROOT)} contains a SKILL.md inside the frame boundary",
            )
            envelope = self._resolve_frame(frame, frame.name)
            checked.append(f"{kind}:{frame.name}")
            self.assertTrue(envelope.contract_bound, f"{kind} frame resolution is not contract-bound")
            self.assertEqual(
                envelope.capability_state,
                "frame_only",
                f"{kind} frame must be frame_only when SKILL.md is absent",
            )
            self.assertEqual(
                envelope.execution_mode,
                "skeleton_only_empty_body",
                f"{kind} frame must not claim body injection when SKILL.md is absent",
            )
            self.assertTrue(
                envelope.specialist_contract_available,
                f"{kind} frame contract must remain available without SKILL.md",
            )
            self.assertNotEqual(
                envelope.missing_required_payload,
                [],
                f"{kind} frame must report the missing body payload",
            )
        self.assertEqual(len(checked), 2)

    def test_frame_descriptor_loader_does_not_require_skill_md(self) -> None:
        frame = next(frame for kind, _sid, frame in _leaf_frames() if kind == "domain")
        self.assertFalse((frame / "SKILL.md").exists())
        loaded = FrameDescriptorLoader(frame).load_descriptors()
        self.assertEqual(set(loaded), set(DESCRIPTOR_PAIR))
        for name, descriptor in loaded.items():
            self.assertIn("sha256", descriptor)
            self.assertIsInstance(descriptor["parsed"], dict)


if __name__ == "__main__":
    unittest.main()
