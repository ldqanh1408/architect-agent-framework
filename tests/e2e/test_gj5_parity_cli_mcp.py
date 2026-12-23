"""GJ-5: CLI vs MCP surface parity across every checkpoint of a v1 scripted run (SPEC_11 S11.3, tier T2)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tests.e2e.gj5_support import ParityChecks, journey, observe_all


class Gj5ParityRestBackendTests(ParityChecks, unittest.TestCase):
    sample = "rest_backend"

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="g5-")
        cls.addClassCleanup(cls._tmp.cleanup)
        base = Path(cls._tmp.name)
        cls.points = journey(cls.sample, base)
        for point in cls.points:
            observe_all(point, base)


if __name__ == "__main__":
    unittest.main()
