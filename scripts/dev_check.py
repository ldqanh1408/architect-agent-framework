#!/usr/bin/env python3
"""Local CI mirror for Architect Agent Framework.

Runs static compilation, lint, type checks, generator drift checks, import/invariant
contracts, notice verification, contract preflight, and DSH Cordis plugin checks.
Pass ``--full`` to also verify reproducible wheel/bundle builds and run pytest.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _codegraph_available() -> bool:
    from architect_framework.infrastructure.code_index.codegraph_adapter import CodeGraphAdapter

    return bool(CodeGraphAdapter().probe(ROOT).available)


def _sanitized_env() -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONUTF8"] = "1"
    env.setdefault("SOURCE_DATE_EPOCH", "1764504000")
    env["AAF_DECISION_RAIL"] = ""
    env["AAF_DECISION_API_KEY"] = ""
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{ROOT}{os.pathsep}{existing_pp}" if existing_pp else str(ROOT)
    return env


def _steps(full: bool) -> list[tuple[str, list[str], bool]]:
    py = sys.executable
    steps: list[tuple[str, list[str], bool]] = [
        ("compileall", [py, "-m", "compileall", "-q", "architect_framework", "scripts"], False),
        ("ruff", [py, "-m", "ruff", "check", "architect_framework", "tests", "scripts"], False),
        ("mypy", [py, "-m", "mypy"], False),
        ("hook-manifests", [py, "scripts/generate_hook_manifests.py", "--check"], False),
        ("plugin-agents", [py, "scripts/generate_plugin_agents.py", "--check"], False),
        ("host-copies", [py, "scripts/sync_host_copies.py", "--check"], False),
        ("version-consistency", [py, "scripts/check_version_consistency.py"], False),
        ("sync-version-check", [py, "scripts/sync_version.py", "--check"], False),
        ("prerequisites", [py, "scripts/sync_prerequisites.py", "--check"], False),
        ("language-support-docs", [py, "scripts/render_language_support.py", "--check"], False),
        ("import-contracts", [py, "scripts/check_import_contracts.py"], False),
        ("mutation-marker-leak", [py, "scripts/check_mutation_marker_leak.py"], False),
        ("zero-heuristic", [py, "scripts/check_zero_heuristic.py"], False),
        ("notice", [py, "scripts/build_notice.py", "--check"], False),
        ("artifact-audit-src", [py, "scripts/audit_artifact.py"], False),
        ("contracts-preflight", [py, "scripts/check_contract_ledger.py"], False),
        ("dsh-build-check", ["node", "integrations/dsh/scripts/build.mjs", "--check"], True),
        ("dsh-node-test", ["node", "--test", "integrations/dsh/test/plugin.test.mjs", "integrations/dsh/test/failures.test.mjs"], True),
    ]
    if full:
        has_codegraph = _codegraph_available()
        t1_cmd = [py, "-m", "pytest", "-q", "-p", "no:xdist", "--ignore=tests/e2e"]
        t2_cmd = [py, "-m", "pytest", "-q", "-p", "no:xdist", "tests/e2e"]
        if not has_codegraph:
            print("[NOTE] codegraph binary not available; skipping CodeGraph-dependent T1/T2 cases.")
            t1_cmd.extend(
                [
                    "--ignore=tests/test_stage1_astgrep.py",
                    "--ignore=tests/test_stage1_parsers_corpus.py",
                    "--ignore=tests/test_stage1_parsers_ts.py",
                ]
            )
            t2_cmd.extend(
                [
                    "-k",
                    "not (Sample_rest_backend or Sample_frontend_app or test_gj_project_kinds or test_gj6_change_and_reverify or gj6)",
                ]
            )
        steps.extend(
            [
                ("reproducible-build", [py, "scripts/check_reproducible_build.py"], False),
                ("pytest-t1", t1_cmd, False),
                ("pytest-t2", t2_cmd, False),
            ]
        )
    return steps


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run standalone public CI checks for AAF.")
    parser.add_argument("--list", action="store_true", help="List steps and exit")
    parser.add_argument("--full", action="store_true", help="Include reproducible build and pytest suites")
    args = parser.parse_args(argv)

    steps = _steps(args.full)
    if args.list:
        for name, cmd, _needs_node in steps:
            print(f"{name}: {' '.join(cmd)}")
        return 0

    env = _sanitized_env()
    has_node = shutil.which("node") is not None
    for name, cmd, needs_node in steps:
        if needs_node and not has_node:
            print(f"[SKIP] {name}: node not found on PATH")
            continue
        print(f"[RUN]  {name}")
        proc = subprocess.run(cmd, cwd=ROOT, env=env, check=False)
        if proc.returncode != 0:
            print(f"[FAIL] {name} exited with {proc.returncode}", file=sys.stderr)
            return proc.returncode
    print("DEV_CHECK=PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
