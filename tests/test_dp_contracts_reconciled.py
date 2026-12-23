"""M4-12 (CON-03): every decision-point, calibration, jev-policy and rollout contract is read by code or absent.

A file counts as read when a module under ``architect_framework`` or ``scripts`` names its path in a loader
call (``load_file("dp/DP-01.yml")``, or ``f"dp/{DP_ID}.yml"`` with a ``DP_ID`` constant) or loads it by index id.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONTRACTS = ROOT / "contracts"
GROUPS = ("dp/*", "calibration/*", "jev-policy.yml", "rollout.yml")
LOADER = re.compile(r"""(?:load_file|load)\(\s*(f?)["']([^"']+)["']""")
DP_ID = re.compile(r"""^DP_ID\s*=\s*["']([^"']+)["']""", re.MULTILINE)


def _contract_reads() -> dict[str, str]:
    reads: dict[str, str] = {}
    for base in ("architect_framework", "scripts"):
        for path in (ROOT / base).rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            dp_id = DP_ID.search(text)
            for is_f, name in LOADER.findall(text):
                if is_f and dp_id:
                    name = name.replace("{DP_ID}", dp_id.group(1))
                reads[name] = path.relative_to(ROOT).as_posix()
    return reads


def _index_paths() -> dict[str, str]:
    import yaml

    index = yaml.safe_load((CONTRACTS / "index.yml").read_text(encoding="utf-8"))
    return {cid: entry["path"] for cid, entry in index["contracts"].items()}


class DecisionPointContractsReconciled(unittest.TestCase):
    def test_every_contract_is_read_by_a_named_code_path_or_absent(self) -> None:
        reads = _contract_reads()
        by_id = _index_paths()
        unread = []
        for pattern in GROUPS:
            for path in sorted(CONTRACTS.glob(pattern)):
                rel = path.relative_to(CONTRACTS).as_posix()
                ids = [cid for cid, p in by_id.items() if p == rel]
                if rel not in reads and not any(cid in reads for cid in ids):
                    unread.append(rel)
        self.assertEqual(unread, [], "contracts no code path reads (delete them with their index entry)")

    def test_the_decision_points_the_ladder_resolves_keep_their_contract(self) -> None:
        reads = _contract_reads()
        for dp in ("dp/DP-01.yml", "dp/DP-05.yml"):
            self.assertIn(dp, reads)
            self.assertTrue((CONTRACTS / dp).is_file(), dp)

    def test_the_index_lists_no_absent_decision_point_family(self) -> None:
        import yaml

        index = yaml.safe_load((CONTRACTS / "index.yml").read_text(encoding="utf-8"))
        for entry in index["contracts"].values():
            self.assertTrue((CONTRACTS / entry["path"]).is_file(), entry["path"])
        for family in index.get("families", []):
            if family["glob"].startswith(("dp/", "calibration/")):
                self.assertTrue(list(CONTRACTS.glob(family["glob"])), family["glob"])


if __name__ == "__main__":
    unittest.main()
