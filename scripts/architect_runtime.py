#!/usr/bin/env python3
"""Cross-platform bootstrap launcher for Architect Agent Framework v1.0.0."""

from __future__ import annotations

import sys
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
if str(PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(PLUGIN_ROOT))

if __name__ == "__main__":
    args = list(sys.argv[1:])
    if args and args[0] == "--bootstrap":
        args = args[1:]
    if args[:1] == ["hook"]:
        # The hook path loads only the decision logic, not the CLI, the MCP server or the Console (K6 cold start).
        from architect_framework.interfaces.hooks import main as hook_main

        sys.exit(hook_main(args[1:]))
    from architect_framework.interfaces.cli.main import main

    sys.exit(main(args))
