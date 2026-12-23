"""M7-05 wiring: `snapshot export` and `snapshot verify` on the CLI, and harness rows in `doctor`."""

from __future__ import annotations

import contextlib
import io
import json
import unittest

from architect_framework.interfaces.cli.main import main as cli_main
from tests.test_export_snapshot import SnapshotBase


def run_cli(argv: list[str]) -> tuple[int, dict]:
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(io.StringIO()):
        code = cli_main(argv)
    return code, json.loads(buffer.getvalue())


class SnapshotCliTests(SnapshotBase):
    def test_export_then_verify_then_tamper(self) -> None:
        out = self.out()
        code, payload = run_cli(["--workspace", str(self.project), "snapshot", "export", "--out", str(out)])
        self.assertEqual((code, payload["status"], payload["live_verification"]), (0, "EXPORTED_NOT_LIVE", False))
        code, payload = run_cli(["snapshot", "verify", str(out)])
        self.assertEqual((code, payload["status"]), (0, "PASS"))
        (out / "plan.json").write_text("{}", encoding="utf-8")
        code, payload = run_cli(["snapshot", "verify", str(out)])
        self.assertEqual((code, payload["status"]), (1, "FAIL"))

    def test_export_into_a_non_empty_folder_is_refused_with_a_code(self) -> None:
        out = self.out()
        out.mkdir()
        (out / "x.txt").write_text("x", encoding="utf-8")
        code, payload = run_cli(["--workspace", str(self.project), "snapshot", "export", "--out", str(out)])
        self.assertEqual(code, 1)
        self.assertIn("code", payload)

    def test_doctor_lists_every_harness_with_its_honest_label(self) -> None:
        code, payload = run_cli(["--workspace", str(self.project), "doctor"])
        labels = {row["harness"]: row["label"] for row in payload["harnesses"]}
        self.assertIn("claude", labels)
        self.assertNotIn("supported", set(labels.values()))


if __name__ == "__main__":
    unittest.main()
