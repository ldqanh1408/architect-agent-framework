#!/usr/bin/env python3
"""Build, install into an isolated target, and exercise the installed v1 runtime."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

ALLOWED_PAYLOAD_ROOTS = frozenset(
    {
        "architect_framework",
        "contracts",
        "exported_skills",
        "agents",
    }
)


def validate_payload_roots(payload_names: set[str]) -> None:
    """Fail closed if a wheel ships an unexpected top-level root."""
    unexpected_tops = sorted(
        {name.split("/", 1)[0] for name in payload_names if "/" in name} - ALLOWED_PAYLOAD_ROOTS
    )
    unexpected_tops = [top for top in unexpected_tops if not top.endswith(".dist-info")]
    if unexpected_tops:
        raise AssertionError("wheel has unexpected top-level payload: " + ", ".join(unexpected_tops))


def main() -> int:
    try:
        from package_wheel import build as build_wheel

        wheel = build_wheel()
        with zipfile.ZipFile(wheel) as archive:
            payload_names = set(archive.namelist())
            # Residual packaging-integrity assertions: the built artifact itself is
            # checked, not only the packager code path.
            git_entries = sorted(
                name for name in payload_names if "/.git/" in "/" + name or name == ".git" or name.startswith(".git/")
            )
            aaf_entries = sorted(
                name
                for name in payload_names
                if "/.aaf/" in "/" + name or name == ".aaf" or name.startswith(".aaf/") or "/.aaf-" in "/" + name
            )
            env_entries = sorted(name for name in payload_names if ".env" in name)
            docs_entries = sorted(
                name
                for name in payload_names
                if name.startswith("docs/") or "/docs/" in "/" + name or "free-plugin-v14" in name
            )
            for label, offenders in (
                ("nested VCS", git_entries),
                ("workspace .aaf state", aaf_entries),
                ("developer env", env_entries),
                ("docs/reference", docs_entries),
            ):
                if offenders:
                    raise AssertionError(
                        f"wheel must not ship {label} payload ({len(offenders)}): " + ", ".join(offenders[:10])
                    )
            required_payload = [
                "architect_framework/__init__.py",
                "contracts/index.yml",
                "contracts/harnesses/claude.yml",
                "exported_skills/_shared/scripts/check_skill_package.py",
                "exported_skills/_shared/scripts/check_output_docs.py",
                "exported_skills/architect-runtime/SKILL.md",
                "agents/architect-leader.md",
            ]
            missing_payload = [
                required
                for required in required_payload
                if not any(name == required or name.startswith(required) for name in payload_names)
            ]
            if missing_payload:
                raise AssertionError("wheel is missing required runtime payload: " + ", ".join(missing_payload))
            validate_payload_roots(payload_names)
            print(
                "WHEEL_RESIDUAL_CHECK=PASS "
                + json.dumps(
                    {
                        "entries": len(payload_names),
                        "git_entries": 0,
                        "aaf_entries": 0,
                        "env_entries": 0,
                        "docs_entries": 0,
                        "required_payload": required_payload,
                    },
                    sort_keys=True,
                )
            )
            forbidden_reference_payloads = [
                name
                for name in payload_names
                if name.endswith("DOCUMENT-TREE-MAXIMAL-FULL.md")
                or name.endswith("DOCUMENT-TREE-MAXIMAL-FULL-UX-REFERENCE.md")
                or name.endswith("DOCUMENT_TREE_SOURCE_LOCK_V1.yml")
                or name.endswith("document_tree_catalog.py")
            ]
            if forbidden_reference_payloads:
                raise AssertionError(
                    "UI/UX reference-tree materials must not be runtime wheel payload: "
                    + ", ".join(sorted(forbidden_reference_payloads))
                )
        with tempfile.TemporaryDirectory(prefix="aaf-wheel-install-") as temporary:
            temp = Path(temporary)
            target = temp / "site"
            target.mkdir()
            install = subprocess.run(
                [sys.executable, "-m", "pip", "install", "--no-deps", "--target", str(target), str(wheel)],
                cwd=temp,
                capture_output=True,
                text=True,
                check=False,
            )
            if install.returncode:
                raise RuntimeError(install.stderr or install.stdout)
            probe = r"""
import json
import os
import sys
import tempfile
from pathlib import Path

site_dir = Path(os.environ["AAF_WHEEL_SITE"]).resolve()
sys.path.insert(0, str(site_dir))

import architect_framework
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.harnesses.registry import HarnessRegistry
from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog
from architect_framework.infrastructure.skills.root_discovery import discover
from architect_framework.interfaces.mcp.server import ArchitectMcpServer

module_file = Path(architect_framework.__file__).resolve()
assert module_file.is_relative_to(site_dir), f"imported outside wheel target {site_dir}: {module_file}"
assert not any(m == "architect_framework.console" or m.startswith("architect_framework.console.") for m in sys.modules)

root = module_file.parent.parent
assert (root / "contracts" / "index.yml").is_file()
assert (root / "contracts" / "harnesses" / "claude.yml").is_file()
assert (root / "exported_skills" / "_shared").is_dir()
assert (root / "exported_skills" / "architect-runtime" / "SKILL.md").is_file()
assert (root / "agents" / "architect-leader.md").is_file()

preflight = ContractRepository(root).preflight_check()
assert preflight["status"] == "PASS", preflight
discovery = discover(root / "exported_skills", root)
assert discovery["counts"]["rejected"] == 0, discovery["rejected"]
assert discovery["counts"]["domain"] > 0 and discovery["counts"]["task"] > 0, discovery["counts"]

with tempfile.TemporaryDirectory(prefix="aaf-installed-workspace-") as workspace_name:
    workspace = Path(workspace_name)
    (workspace / "documents").mkdir()
    (workspace / "documents" / "sample.md").write_text("# installed wheel\n", encoding="utf-8")

    frame_catalog = FrameCatalog(workspace, plugin_root=root)
    frames = frame_catalog.enumerate_leaf_frames()
    assert len(frames) > 0, "installed wheel discovered zero leaf frames"

    harnesses = HarnessRegistry(root, workspace)
    detected_harness, detection_source, _signals = harnesses.detect_with_details()
    assert detected_harness in harnesses.ids(), f"unexpected harness {detected_harness!r}"

    server = ArchitectMcpServer(workspace, contracts_dir=root / "contracts", reviewer_rail=False)
    observed = server.architect_runs_observe()
    assert observed["current_state"] == "UNINITIALIZED", observed

assert not any(m == "architect_framework.console" or m.startswith("architect_framework.console.") for m in sys.modules)
print(json.dumps({
    "package_smoke": "PASS",
    "module_file": str(module_file),
    "plugin_root": str(root),
    "contracts_preflight": preflight["status"],
    "exported_skills_discovery": discovery["counts"],
    "skill_frames": len(frames),
    "detected_harness": detected_harness,
    "detection_source": detection_source,
    "state": observed["current_state"],
    "console_imported": False,
}, sort_keys=True))
"""
            env = os.environ.copy()
            env.pop("PYTHONPATH", None)
            env.pop("AAF_WORKSPACE", None)
            env["PYTHONPATH"] = str(target)
            env["AAF_WHEEL_SITE"] = str(target)
            env.setdefault("AAF_KEY_STORE", str(temp / "key-store"))
            run = subprocess.run(
                [sys.executable, "-c", probe],
                cwd=temp,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            if run.returncode:
                raise RuntimeError(run.stderr or run.stdout)
            print("CLEAN_WHEEL_INSTALL=PASS " + run.stdout.strip())
        return 0
    except Exception as exc:
        print(f"CLEAN_WHEEL_INSTALL=FAIL error={exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
