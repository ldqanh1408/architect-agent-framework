"""Regression: a frame acceptance test must not leave process-wide ports bound to a deleted plugin root."""

from __future__ import annotations

import io
import unittest

from architect_framework.application import ports as app_ports

from tests import test_frame_v2_acceptance as acceptance


class FrameAcceptancePortIsolationTests(unittest.TestCase):
    def test_mcp_projection_test_restores_contract_repo_binding(self) -> None:
        before = dict(app_ports._BOUND)
        suite = unittest.TestSuite(
            [acceptance.TestA1DynamicDiscovery("test_acc004_mcp_lists_and_inspects_new_frame_without_code_edit")]
        )
        result = unittest.TextTestRunner(stream=io.StringIO()).run(suite)
        self.assertTrue(result.wasSuccessful())
        self.assertEqual(app_ports._BOUND, before)
        root = app_ports.get_contract_repo().root
        self.assertTrue((root / "contracts" / "dp" / "DP-01.yml").is_file(), root)


if __name__ == "__main__":
    unittest.main()
