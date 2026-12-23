"""P04-02: skill roots (SPEC_10 S10.4): order and priority, the env list replacing the config list, invalid roots reported and skipped, the CLI verbs."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from architect_framework.domain.errors import PipelineError
from architect_framework.infrastructure.skills import skill_roots as sr

ROOT = Path(__file__).resolve().parents[1]
BUNDLED = ROOT / "exported_skills"
OWNER_REPO = Path(os.environ.get("AAF_OWNER_SKILLS_REPO") or (ROOT / "tests" / "fixtures" / "skill-roots" / "full_package_min"))


def link_dir(link: Path, target: Path) -> None:
    """A symbolic link, else a junction on Windows (no privilege needed); raises OSError when neither can be made."""
    try:
        os.symlink(target, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        done = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, text=True) if os.name == "nt" else None
        if done is None or done.returncode != 0:
            raise OSError("cannot create a link here") from None


def make_root(base: Path, name: str, leaves: list[str], kind: str = "domains") -> Path:
    root = base / name
    for leaf in leaves:
        folder = root / kind / leaf
        folder.mkdir(parents=True)
        (folder / sr.LEAF_MARKER).write_text("skill_id: x\n", encoding="utf-8")
    return root


class RootsCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.home = self.base / "home"
        self.home.mkdir()

    def set_config(self, roots: list[str]) -> None:
        path = sr.user_config_path(self.home)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"skill_roots": roots, "keep": 1}), encoding="utf-8")


class ResolutionTests(RootsCase):
    def test_bundled_first_then_user_roots_in_order_and_the_later_one_wins_a_leaf(self) -> None:
        a = make_root(self.base, "a", ["01_x/leaf-one", "01_x/leaf-two"])
        b = make_root(self.base, "b", ["01_x/leaf-two", "02_y/leaf-three"])
        self.set_config([str(a), str(b)])
        roots = sr.resolve(BUNDLED, {}, self.home)
        self.assertEqual([r.origin for r in roots], ["bundled", "config", "config"])
        self.assertEqual([r.path for r in roots[1:]], [str(a), str(b)])
        rows = {r["id"]: r for r in sr.leaves(roots[1:])}
        self.assertEqual(rows["01_x/leaf-two"]["origin_root"], str(b))
        self.assertEqual(rows["01_x/leaf-two"]["overridden"], [str(a)])
        self.assertEqual(rows["01_x/leaf-one"]["origin_root"], str(a))
        self.assertEqual(rows["02_y/leaf-three"]["overridden"], [])

    def test_the_env_list_replaces_the_config_list(self) -> None:
        a = make_root(self.base, "a", ["01_x/one"])
        b = make_root(self.base, "b", ["01_x/two"])
        self.set_config([str(a)])
        roots = sr.resolve(BUNDLED, {sr.ENV: str(b)}, self.home)
        self.assertEqual([(r.origin, r.path) for r in roots[1:]], [("env", str(b))])
        self.assertEqual(sr.user_roots({sr.ENV: ""}, self.home), ([str(a)], "config"))

    def test_a_missing_or_empty_root_is_reported_and_skipped_and_the_run_may_go_on(self) -> None:
        good = make_root(self.base, "good", ["01_x/one"])
        empty = self.base / "empty"
        empty.mkdir()
        self.set_config([str(self.base / "gone"), str(empty), str(good)])
        roots = sr.resolve(BUNDLED, {}, self.home)
        reasons = {Path(e["root"]).name: e["reason"] for e in sr.errors(roots)}
        self.assertIn("does not exist", reasons["gone"])
        self.assertIn("neither", reasons["empty"])
        self.assertEqual({e["code"] for e in sr.errors(roots)}, {"ERR-SKILL-ROOT-INVALID"})
        self.assertTrue(sr.can_start(roots))
        self.assertEqual([r["origin_root"] for r in sr.leaves(roots) if r["id"] == "01_x/one"], [str(good)])

    def test_a_broken_bundled_root_stops_the_start(self) -> None:
        roots = sr.resolve(self.base / "nope", {}, self.home)
        self.assertFalse(sr.can_start(roots))

    def test_the_same_folder_listed_twice_counts_once(self) -> None:
        a = make_root(self.base, "a", ["01_x/one"])
        self.set_config([str(a), str(a)])
        self.assertEqual(len(sr.resolve(BUNDLED, {}, self.home)), 2)

    def test_the_bundled_root_gives_the_344_frames_with_their_origin(self) -> None:
        rows = sr.leaves(sr.resolve(BUNDLED, {}, self.home))
        self.assertEqual(len(rows), 344)
        self.assertTrue(all(r["origin"] == "bundled" and r["overridden"] == [] for r in rows))


class RefusalTests(RootsCase):
    def test_traversal_unc_relative_and_null_byte_are_refused(self) -> None:
        good = make_root(self.base, "good", ["01_x/one"])
        for text, word in (
            (str(good / ".." / "good"), "parent step"),
            ("\\\\server\\share\\skills", "network"),
            ("//server/share/skills", "network"),
            ("relative/skills", "not absolute"),
            ("", "empty"),
            (str(good) + "\x00", "null"),
        ):
            reason = sr.invalid_reason(text)
            self.assertIsNotNone(reason, text)
            self.assertIn(word, reason or "", text)

    def test_a_link_root_is_refused(self) -> None:
        target = make_root(self.base, "real", ["01_x/one"])
        link = self.base / "link"
        try:
            link_dir(link, target)
        except OSError:
            self.skipTest("this account cannot create links")
        self.assertIn("link", sr.invalid_reason(str(link)) or "")

    def test_a_linked_leaf_inside_a_root_is_not_listed(self) -> None:
        outside = make_root(self.base, "outside", ["01_x/secret"])
        root = make_root(self.base, "root", ["01_x/one"])
        try:
            link_dir(root / "domains" / "01_x" / "escape", outside / "domains" / "01_x" / "secret")
        except OSError:
            self.skipTest("this account cannot create links")
        ids = [r["id"] for r in sr.leaves([sr.SkillRoot(str(root), "config", None)])]
        self.assertEqual(ids, ["01_x/one"])

    def test_add_refuses_a_bad_root_and_writes_nothing(self) -> None:
        with self.assertRaises(PipelineError) as caught:
            sr.add_root(str(self.base / "gone"), self.home)
        self.assertEqual(caught.exception.code, "ERR-SKILL-ROOT-INVALID")
        self.assertFalse(sr.user_config_path(self.home).exists())

    def test_add_and_remove_keep_the_other_keys_and_do_not_repeat(self) -> None:
        good = make_root(self.base, "good", ["01_x/one"])
        self.set_config([])
        sr.add_root(str(good), self.home)
        sr.add_root(str(good), self.home)
        data = json.loads(sr.user_config_path(self.home).read_text(encoding="utf-8"))
        self.assertEqual((data["skill_roots"], data["keep"]), ([str(good)], 1))
        _, removed = sr.remove_root(str(good), self.home)
        self.assertTrue(removed)
        self.assertEqual(json.loads(sr.user_config_path(self.home).read_text(encoding="utf-8"))["skill_roots"], [])
        self.assertFalse(sr.remove_root(str(good), self.home)[1])


@unittest.skipUnless(OWNER_REPO.is_dir(), "the owner's authoring repository is not on this machine")
class OwnerRepositoryTests(RootsCase):
    def snapshot(self) -> list[tuple[str, int, int]]:
        rows = []
        for sub in ("domains", "tasks"):
            for path in sorted((OWNER_REPO / sub).rglob("*")):
                if path.is_file():
                    stat = path.stat()
                    rows.append((path.as_posix(), stat.st_size, stat.st_mtime_ns))
        return rows

    def test_the_owner_repository_is_a_valid_root_and_is_only_read(self) -> None:
        before = self.snapshot()
        roots = sr.resolve(BUNDLED, {sr.ENV: str(OWNER_REPO)}, self.home)
        self.assertTrue(roots[1].valid, roots[1].reason)
        rows = sr.leaves(roots)
        self.assertTrue(any(r["origin_root"] == str(OWNER_REPO) for r in rows))
        self.assertEqual(self.snapshot(), before, "a skill root was written")


class CliTests(RootsCase):
    def run_cli(self, *args: str, env_extra: dict[str, str] | None = None) -> tuple[int, dict]:
        env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE") and k != sr.ENV}
        env.update({"HOME": str(self.home), "USERPROFILE": str(self.home), "PYTHONIOENCODING": "utf-8", **(env_extra or {})})
        done = subprocess.run([sys.executable, str(ROOT / "scripts" / "architect_runtime.py"), "--bootstrap", *args], capture_output=True, text=True, encoding="utf-8", timeout=120, cwd=self.base, env=env)
        return done.returncode, json.loads(done.stdout)

    def test_add_list_overrides_and_remove(self) -> None:
        user = make_root(self.base, "user", ["01-business/business-architect", "11-game-architecture/game-architect"])
        code, added = self.run_cli("config", "add", "skill-root", str(user))
        self.assertEqual((code, added["status"]), (0, "SUCCESS"))
        code, listed = self.run_cli("skills", "list")
        self.assertEqual(code, 0)
        self.assertEqual([r["origin"] for r in listed["roots"]], ["bundled", "config"])
        by_id = {r["id"]: r for r in listed["leaves"]}
        self.assertEqual(by_id["11-game-architecture/game-architect"]["origin_root"], str(user))
        self.assertEqual(by_id["01-business/business-architect"]["origin_root"], str(user))
        code, only = self.run_cli("skills", "list", "--overrides")
        self.assertEqual([r["id"] for r in only["leaves"]], ["01-business/business-architect"])
        code, removed = self.run_cli("config", "remove", "skill-root", str(user))
        self.assertTrue(removed["removed"])
        self.assertEqual(self.run_cli("skills", "list")[1]["leaf_count"], 344)

    def test_a_bad_root_is_refused_by_add_and_reported_by_list(self) -> None:
        gone = str(self.base / "gone")
        code, refused = self.run_cli("config", "add", "skill-root", gone)
        self.assertEqual((code, refused["code"]), (2, "ERR-SKILL-ROOT-INVALID"))
        code, listed = self.run_cli("skills", "list", env_extra={sr.ENV: gone})
        self.assertEqual(code, 0)
        self.assertEqual(listed["errors"][0]["code"], "ERR-SKILL-ROOT-INVALID")
        self.assertEqual(listed["leaf_count"], 344)


if __name__ == "__main__":
    unittest.main()
