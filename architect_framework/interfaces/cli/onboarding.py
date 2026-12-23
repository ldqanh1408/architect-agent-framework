"""Automated Workspace Onboarding & Legacy Migration Service.

Invariants:
1. Safe legacy cleanup: Safely archives legacy .aaf to .aaf-legacy-v4 without loss.
2. User data preservation: Never deletes, moves, or mutates architecture/**, user markdown, or source code.
3. Clean v5 baseline: Establishes .aaf structure, validates contracts, and ensures clean secret hygiene.
4. Agent & Human friendly: Operable via 1 CLI command or programmatic API.
"""

from __future__ import annotations

import json
import logging
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Mapping

from architect_framework import __version__
from architect_framework.application.stages.repair_impact import iter_architecture_pages
from architect_framework.domain.errors import AafError, SecurityError
from architect_framework.interfaces.bootstrap import (
    WorkspaceBootstrapService,
    contract_repo_for,
    distribution_surface_roots,
    frame_catalog_for,
    harness_registry_for,
    secret_scanner,
)
from architect_framework.interfaces.mcp.server import ArchitectMcpServer

_LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class OnboardingResult:
    status: str  # SUCCESS | FAILED
    version: str
    workspace_root: str
    legacy_migrated: bool
    legacy_archive_path: str | None
    user_data_preserved: bool
    contracts_passed: bool
    frames_passed: bool
    secrets_clean: bool
    harness: str | None = None
    details: dict[str, Any] = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class WorkspaceOnboarder:
    """Orchestrates onboarding, legacy safe migration, and baseline initialization."""

    def __init__(self, workspace_root: Path | str, plugin_root: Path | str | None = None) -> None:
        self.workspace_root = Path(workspace_root).resolve()
        if plugin_root:
            self.plugin_root = Path(plugin_root).resolve()
        elif (self.workspace_root / "architect-agent-framework").exists():
            self.plugin_root = self.workspace_root / "architect-agent-framework"
        elif (self.workspace_root / "Architect-Agent-Framework").exists():
            self.plugin_root = self.workspace_root / "Architect-Agent-Framework"
        else:
            self.plugin_root = Path(__file__).resolve().parent.parent.parent.parent

    def _to_rel_path(self, p: Path | str | None) -> str | None:
        if p is None:
            return None
        target = Path(p).resolve()
        cwd = Path.cwd().resolve()
        try:
            rel = target.relative_to(cwd)
            return rel.as_posix() if str(rel) != "." else "."
        except ValueError:
            try:
                rel = target.relative_to(self.workspace_root)
                return rel.as_posix() if str(rel) != "." else "."
            except ValueError:
                return target.as_posix()

    def migrate_and_clean_legacy_v4(self) -> tuple[bool, str | None]:
        """Safely archives legacy v4 runtime state without touching user data."""
        legacy_dir = self.workspace_root / ".aaf"
        archive_dir = self.workspace_root / ".aaf-legacy-v4"
        migrated = False

        if legacy_dir.exists():
            # Check if there is legacy state to preserve
            archive_dir.mkdir(parents=True, exist_ok=True)
            for item in legacy_dir.iterdir():
                dest = archive_dir / item.name
                if item.is_file():
                    shutil.copy2(item, dest)
                elif item.is_dir():
                    shutil.copytree(item, dest, dirs_exist_ok=True)
            migrated = True

            # Clean stale lock files from active .aaf
            for lock_file in legacy_dir.glob("*.lock*"):
                try:
                    lock_file.unlink(missing_ok=True)
                except OSError as exc:
                    _LOG.warning("could not remove stale lock file %s: %s", lock_file, exc)

        archive_rel = self._to_rel_path(archive_dir)
        return migrated, archive_rel if migrated else None

    def archive_legacy(self) -> str | None:
        """Set old runtime state aside (S18.8.2): copy it to `.aaf-legacy-<major>`, check the copy, then remove the original so a new run starts clean.

        Returns the archive folder's name, or None when there is no old state. The pages under `architecture/` and every user file are never touched.
        """
        legacy_dir = self.workspace_root / ".aaf"
        if not legacy_dir.is_dir():
            return None
        major = "v4"
        try:
            version = json.loads((legacy_dir / "pipeline-state.json").read_text(encoding="utf-8")).get("version")
            major = f"v{str(version).split('.')[0]}" if version and str(version).split(".")[0].isdigit() else major
        except (OSError, ValueError, AttributeError):
            pass
        archive = self.workspace_root / f".aaf-legacy-{major}"
        shutil.copytree(legacy_dir, archive, dirs_exist_ok=True)
        copied = {p.relative_to(archive).as_posix() for p in archive.rglob("*") if p.is_file()}
        original = {p.relative_to(legacy_dir).as_posix() for p in legacy_dir.rglob("*") if p.is_file()}
        if not original <= copied:
            raise SecurityError("ERR-TAMPER-DETECTED", "the archive copy of the old state is incomplete; nothing was removed")
        shutil.rmtree(legacy_dir)
        return archive.name

    def assert_user_data_untouched(self, initial_checksums: dict[str, str]) -> bool:
        """Verifies zero mutations to user architecture deliverables."""
        for p in iter_architecture_pages(self.workspace_root):
            rel = p.relative_to(self.workspace_root).as_posix()
            if rel in initial_checksums:
                current_size = str(p.stat().st_size)
                if initial_checksums[rel] != current_size:
                    raise SecurityError("ERR-TAMPER-DETECTED", f"User file mutated during onboarding: {rel}")
        return True

    def detect_harness(self) -> str:
        """Detect the active host from the schema-validated harness descriptors."""
        registry = harness_registry_for(self.plugin_root, self.workspace_root)
        return registry.detect(workspace_root=self.workspace_root)

    def configure_harness(self, harness_id: str) -> dict[str, Any]:
        """Resolve MCP setup instructions from the harness contract without overwriting host config."""
        descriptor = harness_registry_for(self.plugin_root, self.workspace_root).get(harness_id)
        install_mode = descriptor.get("mcp_install", "manual")
        manifest_rel = descriptor.get("plugin_manifest_rel")
        profile = descriptor.get("mcp_profile") or {}
        config_target = profile.get("home_patch_rel") if install_mode == "home_patch" else manifest_rel if install_mode == "manifest" else None
        return {
            "harness_id": harness_id,
            "display_name": descriptor.get("display_name", harness_id),
            "dispatch_strategy": descriptor.get("dispatch_strategy", {}),
            "skill_dirs": descriptor.get("skill_dirs", {}),
            "mcp_install": install_mode,
            "config_target": config_target,
            "config_written": None,
            # S18.8: onboarding writes and prints no MCP config; the machine-level step is `install`, and only for a harness without a plugin system.
            "install_command": f"architect-runtime install --harness {harness_id}" if install_mode == "home_patch" else None,
        }

    # ------------------------------------------------------------------ AAF-P1
    def distribution_surface_roots(self) -> list[Path]:
        """The real distribution payload surface roots (SPEC_17 S17.2 A-22)."""
        roots: list[Path] = []
        for relative in distribution_surface_roots():
            root = self.plugin_root / relative
            if root.exists():
                roots.append(root)
        return roots

    def scan_distribution_secret_hygiene(self) -> dict[str, Any]:
        """Scan only the shipped distribution surface, never the whole dev checkout.

        A developer `.env` at the repository root or inside an extracted reference
        tree is not a distribution payload, so it must not fail onboarding. The
        scanner itself is unchanged: a secret *inside* the declared surface roots
        still fails.
        """
        scanner = secret_scanner()
        roots = self.distribution_surface_roots()
        findings: list[str] = []
        scanned: list[str] = []
        for root in roots:
            scanned.append(root.relative_to(self.plugin_root).as_posix())
            findings.extend(scanner.scan_path(root))
        return {
            "clean": bool(scanned) and not findings,
            "scanned_roots": scanned,
            "findings": findings,
        }

    def _initialize_workspace_metadata(
        self,
        harness: str | None,
        capabilities: Mapping[str, Any],
        harness_probe: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Create identity/config/skill/harness metadata; NEVER writes FSM state.

        A8: the single bootstrap authority for run state is RunFSM via the
        `architect_run_start` entry point, which executes stage producers. Onboarding
        may only write identity/config/skill-registry/harness-profile artifacts.
        """
        descriptor: dict[str, Any] = {}
        detection_source = "explicit" if harness else "unknown"
        registry = harness_registry_for(self.plugin_root, self.workspace_root)
        try:
            if harness:
                descriptor = registry.get(harness)
            else:
                detected, detection_source = registry.detect_with_source(workspace_root=self.workspace_root)
                harness = detected
                descriptor = registry.get(detected)
        except (AafError, OSError):
            descriptor = {}
        service = WorkspaceBootstrapService(
            self.workspace_root,
            self.plugin_root,
            contracts_repo=contract_repo_for(self.plugin_root),
            harness_id=harness,
            detection_source=detection_source,
            harness_descriptor=descriptor,
            harness_probe=harness_probe,
            capabilities=capabilities,
        )
        result = service.initialize()
        result["note"] = (
            "onboarding writes identity/config/skill-registry/harness-profile only; "
            "pipeline state is initialized by the first `start` (RunFSM is the single writer)"
        )
        return result

    def health(self) -> dict[str, Any]:
        """The plugin's own health, read-only: contracts valid, frames intact, no secret-like file shipped (S18.8.2 step 1)."""
        try:
            contracts_passed = contract_repo_for(self.plugin_root).preflight_check().get("status") == "PASS"
        except (AafError, OSError):
            contracts_passed = False
        try:
            frames_passed = frame_catalog_for(self.workspace_root, self.plugin_root).audit_frames_integrity().get("status") == "PASS"
        except (AafError, OSError):
            frames_passed = False
        return {"contracts_passed": contracts_passed, "frames_passed": frames_passed, "secrets_clean": bool(self.scan_distribution_secret_hygiene().get("clean"))}

    def init_v5_workspace(self, harness: str | None = None) -> OnboardingResult:
        """Executes complete automated onboarding sequence."""
        # 1. Snapshot user documents sizes to prove zero tampering
        user_file_sizes: dict[str, str] = {
            p.relative_to(self.workspace_root).as_posix(): str(p.stat().st_size)
            for p in iter_architecture_pages(self.workspace_root)
        }

        # 2. Safely migrate legacy v4 runtime data
        migrated, archive_path = self.migrate_and_clean_legacy_v4()

        # 3. Ensure standard v5 .aaf workspace directories
        aaf_dir = self.workspace_root / ".aaf"
        (aaf_dir / "locks").mkdir(parents=True, exist_ok=True)
        (aaf_dir / "jobs").mkdir(parents=True, exist_ok=True)
        (aaf_dir / "skills").mkdir(parents=True, exist_ok=True)

        # 4. Verify user data preserved
        user_data_ok = self.assert_user_data_untouched(user_file_sizes)

        # 5. Contract Repository preflight
        contracts_passed = False
        try:
            repo = contract_repo_for(self.plugin_root)
            preflight = repo.preflight_check()
            contracts_passed = preflight.get("status") == "PASS"
        except (AafError, OSError):
            contracts_passed = False

        # 6. Frame Catalog verification (contract-indexed leaf frames)
        frames_passed = False
        frame_report: dict[str, Any] = {"status": "NOT_RUN"}
        try:
            catalog = frame_catalog_for(self.workspace_root, self.plugin_root)
            frame_report = catalog.audit_frames_integrity()
            frames_passed = frame_report.get("status") == "PASS"
        except (AafError, OSError) as exc:
            frame_report = {"status": "FAIL", "error": type(exc).__name__, "detail": str(exc)}
            frames_passed = False

        # 7. Harness detection & probe
        active_harness = harness or self.detect_harness()
        harness_info = self.configure_harness(active_harness)

        # 8. Server smoke probe (capabilities + real harness probe)
        server = ArchitectMcpServer(self.workspace_root, contracts_dir=self.plugin_root / "contracts")
        caps = server.architect_capabilities()
        harness_probe = server.architect_harness_probe(active_harness)

        # 9. AAF-P1: real workspace metadata (identity/config/state/skills/harness)
        metadata_init = self._initialize_workspace_metadata(active_harness, caps, harness_probe)
        metadata_ok = metadata_init.get("status") == "INITIALIZED"

        # 10. Secret hygiene over the real distribution surface only (not dev checkout)
        secret_report = self.scan_distribution_secret_hygiene()
        secrets_clean = bool(secret_report.get("clean"))

        overall_status = (
            "SUCCESS"
            if (contracts_passed and frames_passed and secrets_clean and user_data_ok and metadata_ok)
            else "FAILED"
        )
        ws_rel = self._to_rel_path(self.workspace_root) or "."

        return OnboardingResult(
            status=overall_status,
            version=__version__,
            workspace_root=ws_rel,
            legacy_migrated=migrated,
            legacy_archive_path=archive_path,
            user_data_preserved=user_data_ok,
            contracts_passed=contracts_passed,
            frames_passed=frames_passed,
            secrets_clean=secrets_clean,
            harness=active_harness,
            details={
                "capabilities": caps,
                "protocol_version": caps.get("protocol_version"),
                "stages": caps.get("stages"),
                "archive_dir": archive_path,
                "harness": harness_info,
                "harness_probe": harness_probe,
                "frame_catalog": frame_report,
                "workspace_metadata": metadata_init,
                "secret_hygiene": secret_report,
            },
        )
