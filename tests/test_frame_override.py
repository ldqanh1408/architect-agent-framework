"""P04-04: merge of skill roots, a higher-priority root replaces a whole leaf (SPEC_10 S10.4, S10.7)."""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from architect_framework.infrastructure.skills.frame_merge import merge
from architect_framework.infrastructure.skills.skill_roots import SkillRoot

ROOT = Path(__file__).resolve().parents[1]
BUNDLED = ROOT / "exported_skills"
USER_MIN = ROOT / "tests" / "fixtures" / "skill-roots" / "user_root_min"
OVERRIDDEN = "domain:01-business/business-architect"
ADDED = "domain:11-game-architecture/game-architect"


def roots(*user: Path) -> list[SkillRoot]:
    return [SkillRoot(str(BUNDLED), "bundled", None), *[SkillRoot(str(p), "config", None) for p in user]]


class MergeTests(unittest.TestCase):
    def test_a_bundled_root_alone_has_344_leaves_and_no_override(self) -> None:
        merged = merge(roots(), ROOT)
        self.assertEqual(len(merged["leaves"]), 344)
        self.assertEqual(merged["rejected"], [])
        self.assertTrue(all("overridden_origin" not in x for x in merged["leaves"]))

    def test_a_user_root_overrides_one_leaf_and_adds_a_domain(self) -> None:
        merged = merge(roots(USER_MIN), ROOT)
        by_key = {x["key"]: x for x in merged["leaves"]}
        # USER_MIN overrides 1 bundled leaf (business-architect) and adds 3 leaves:
        # commercial-architect, game-architect, and task pci-scope-review (344 - 1 + 4 = 347, S10.12, P04-16)
        self.assertEqual(len(by_key), 347)
        over = by_key[OVERRIDDEN]
        self.assertEqual(over["origin_root"], str(USER_MIN))
        self.assertEqual(over["overridden_origin"], str(BUNDLED))
        self.assertTrue(over["path"].startswith(str(USER_MIN)))
        added = by_key[ADDED]
        self.assertEqual(added["origin_root"], str(USER_MIN))
        self.assertNotIn("overridden_origin", added)
        untouched = by_key["domain:02-domain/" + next(k.split("/")[1] for k in by_key if k.startswith("domain:02-domain/"))]
        self.assertEqual(untouched["origin_root"], str(BUNDLED))

    def test_the_whole_leaf_is_replaced_never_a_field(self) -> None:
        merged = merge(roots(USER_MIN), ROOT)
        over = next(x for x in merged["leaves"] if x["key"] == OVERRIDDEN)
        bundled = next(x for x in merge(roots(), ROOT)["leaves"] if x["key"] == OVERRIDDEN)
        self.assertNotEqual(over["descriptor_digests"], bundled["descriptor_digests"])
        self.assertEqual(Path(over["path"]), USER_MIN / "domains/01-business/business-architect")

    def test_a_later_user_root_wins_over_an_earlier_one_and_the_chain_is_kept(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            second = Path(tmp) / "second"
            shutil.copytree(USER_MIN, second)
            merged = merge(roots(USER_MIN, second), ROOT)
            over = next(x for x in merged["leaves"] if x["key"] == OVERRIDDEN)
            self.assertEqual(over["origin_root"], str(second))
            self.assertEqual(over["overridden_origin"], str(USER_MIN))
            self.assertEqual(over["overridden_chain"], [str(BUNDLED), str(USER_MIN)])

    def test_an_invalid_leaf_does_not_replace_the_leaf_below_it(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad"
            shutil.copytree(USER_MIN, bad)
            (bad / "domains/01-business/business-architect/workspace-template.yml").unlink()
            merged = merge(roots(bad), ROOT)
            over = next(x for x in merged["leaves"] if x["key"] == OVERRIDDEN)
            self.assertEqual(over["origin_root"], str(BUNDLED))
            self.assertEqual([r["rel_path"] for r in merged["rejected"]], ["domains/01-business/business-architect"])

    def test_the_same_leaf_name_twice_in_one_root_rejects_both_and_names_both_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dup = Path(tmp) / "dup"
            shutil.copytree(USER_MIN, dup)
            twin = dup / "domains/10-documentation/game-architect"
            shutil.copytree(dup / "domains/11-game-architecture/game-architect", twin)
            for name in ("skill-contract.yml", "workspace-template.yml"):
                (twin / name).write_text((twin / name).read_text(encoding="utf-8").replace("11-game-architecture", "10-documentation"), encoding="utf-8")
            merged = merge(roots(dup), ROOT)
            codes = [(r["code"], r["rel_path"]) for r in merged["rejected"] if r["skill_id"] == "game-architect" and "appears twice" in r["message"]]
            self.assertEqual(len(codes), 2, merged["rejected"])
            self.assertTrue(all(c == "ERR-FRAME-INVALID" for c, _ in codes))
            message = merged["rejected"][-1]["message"]
            self.assertIn("11-game-architecture", message)
            self.assertIn("10-documentation", message)
            self.assertNotIn(ADDED, {x["key"] for x in merged["leaves"]})

    def test_the_digest_is_stable_and_changes_with_a_descriptor(self) -> None:
        first = merge(roots(USER_MIN), ROOT)["catalog_digest"]
        self.assertEqual(first, merge(roots(USER_MIN), ROOT)["catalog_digest"])
        self.assertNotEqual(first, merge(roots(), ROOT)["catalog_digest"])
        with tempfile.TemporaryDirectory() as tmp:
            changed = Path(tmp) / "changed"
            shutil.copytree(USER_MIN, changed)
            path = changed / "domains/11-game-architecture/game-architect/skill-contract.yml"
            path.write_text(path.read_text(encoding="utf-8").replace("role: ", "role: changed ", 1), encoding="utf-8")
            self.assertNotEqual(first, merge(roots(changed), ROOT)["catalog_digest"])

    def test_an_invalid_root_is_listed_with_its_reason_and_contributes_nothing(self) -> None:
        merged = merge([*roots(), SkillRoot("Z:/nowhere", "env", "the folder does not exist")], ROOT)
        self.assertEqual(len(merged["leaves"]), 344)
        self.assertEqual(merged["roots"][-1]["valid"], False)


if __name__ == "__main__":
    unittest.main()
