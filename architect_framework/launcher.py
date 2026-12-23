"""Launcher for architect-runtime entrypoint."""

from __future__ import annotations

import sys
from architect_framework.interfaces.cli.main import main

if __name__ == "__main__":
    sys.exit(main())
