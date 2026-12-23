#!/usr/bin/env python3
"""Check a workspace using the same read-only onboarding command as architect-runtime."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
if str(PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(PLUGIN_ROOT))

from architect_framework.interfaces.cli.main import main as runtime_main


def main() -> int:
    parser = argparse.ArgumentParser(description="Check an Architect Agent Framework workspace")
    parser.add_argument("--workspace", default=".", help="Workspace root (default: current directory)")
    parser.add_argument("--plugin-root", default=None, help="Checkout root (defaults to this script's checkout)")
    parser.add_argument("--harness", default=None, help="Target harness identifier")
    parser.add_argument("--json", action="store_true", help="Accepted for compatibility; output is always JSON")
    parser.add_argument("--install-wheel", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    if sys.version_info < (3, 12):
        print(f"[FATAL] Python >= 3.12 required. Current: {sys.version}", file=sys.stderr)
        return 1
    if args.install_wheel:
        parser.error("install wheels separately with pip; workspace checks do not install packages")
    if args.plugin_root and Path(args.plugin_root).resolve() != PLUGIN_ROOT:
        parser.error("--plugin-root must match this script's checkout")

    command = ["--workspace", str(Path(args.workspace).resolve()), "onboard", "--json"]
    if args.harness is not None:
        command.extend(["--harness", args.harness])
    return runtime_main(command)


if __name__ == "__main__":
    sys.exit(main())
