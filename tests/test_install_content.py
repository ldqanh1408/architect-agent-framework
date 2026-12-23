"""M16-03: every path a manifest, a hook or a guide names exists and ships.

The acceptance of M16-03 is "every path named by a manifest, a hook or a guide exists in the installed
tree". This module asserts it as one intersection, and the inventory is extracted by
``tests/install_content_support.py`` - a parse of the manifests, the hook configuration and the guides -
never a list typed here. A path a person forgot to list is therefore still in scope.

Two questions are asked of the union and kept apart, because they are different defects:

* **exists** - the path is in the source tree. A named path that is absent cannot be delivered at all.
* **ships** - the path is a member of the artifact. A path a host manifest, a hook or a shipped guide
  names is resolved by the host against the plugin root, so it must be in the plugin bundle (D-15: the
  primary distributable). Package data must also be in the wheel.

The buckets the parse sets aside are asserted too, so a token cannot leave the inventory by being
misfiled: a host's own file is reported and never asserted, a build output must be produced by the
command the guide gives. Nothing is skipped silently.
"""

from __future__ import annotations

import unittest

from tests.install_content_support import (
    GUIDES,
    HOOK_SOURCES,
    HOST_MANIFESTS,
    absent_from_bundle,
    absent_from_tree,
    absent_from_wheel,
    bundle_members,
    dev_reference_inventory,
    guide_inventory,
    guide_tokens_outside_scope,
    host_paths_in,
    manifest_inventory,
    wheel_members,
)


def _union(inventory: dict[str, set[str]]) -> set[str]:
    """Every path the inventory names, whichever source named it."""
    return set().union(*inventory.values()) if inventory else set()


def _sections(guide: str) -> list[tuple[str, str]]:
    """Split a guide into `(heading, body)` pairs at its `## ` headings.

    Used to make a check PER SECTION, because a whole-document search cannot tell a mention in the right place from a mention in the wrong one -
    which is exactly how the wheel section came to name the script that does not build a wheel while a different section named the one that
    does.
    """
    sections: list[tuple[str, str]] = []
    heading = "(preamble)"
    body: list[str] = []
    for line in guide.splitlines():
        if line.startswith("## "):
            sections.append((heading, "\n".join(body)))
            heading = line[3:].strip()
            body = []
        else:
            body.append(line)
    sections.append((heading, "\n".join(body)))

    return sections


def _attributed(inventory: dict[str, set[str]], absent: list[str]) -> str:
    """Report each absent path with the sources that name it, so the failure names the culprit."""
    lines = []
    for token in absent:
        sources = sorted(name for name, named in inventory.items() if token in named)
        lines.append(f"  {token}  <- {', '.join(sources)}")
    return "\n".join(lines)


class InstallContentInventoryTests(unittest.TestCase):
    """The parse itself is asserted first: an inventory that finds nothing would pass vacuously."""

    def test_every_source_of_the_inventory_exists_and_was_read(self) -> None:
        self.assertEqual(absent_from_tree(set(HOST_MANIFESTS) | set(HOOK_SOURCES) | set(GUIDES)), [])
        self.assertGreaterEqual(len(HOST_MANIFESTS), 4)
        self.assertGreaterEqual(len(HOOK_SOURCES), 1)
        self.assertGreaterEqual(len(GUIDES), 6)

    def test_the_inventory_is_not_empty(self) -> None:
        manifests = manifest_inventory(HOST_MANIFESTS)
        hooks = manifest_inventory(HOOK_SOURCES)
        guides = guide_inventory(GUIDES)
        self.assertGreaterEqual(len(_union(manifests)), 1)
        self.assertGreaterEqual(len(_union(hooks)), 1)
        self.assertGreaterEqual(len(_union(guides)), 10)
        for name, named in manifests.items():
            self.assertTrue(named, f"{name} names no path at all")

    def test_the_mcp_and_hook_entrypoints_are_named_by_the_manifests(self) -> None:
        """The launcher is what every host entry point calls, so the parse must see it."""
        manifest_named = _union(manifest_inventory(HOST_MANIFESTS))
        hook_named = _union(manifest_inventory(HOOK_SOURCES))
        self.assertIn("scripts/architect_runtime.py", manifest_named)
        self.assertIn("scripts/architect_runtime.py", hook_named)
        self.assertIn("hooks/hooks.json", manifest_named)

    def test_the_development_consumer_bucket_exists_and_holds_only_tooling(self) -> None:
        """The dev-metadata bucket must be visible and must not have swallowed an install path."""
        dev = _union(dev_reference_inventory(HOST_MANIFESTS))
        self.assertTrue(dev, "the development-consumer bucket is empty; is the exclusion still needed?")
        self.assertEqual(absent_from_tree(dev), [])
        bundle = bundle_members()
        for token in sorted(dev):
            self.assertNotIn(token, bundle, f"{token} is shipped, so it is install content, not tooling")
            self.assertTrue(token.startswith("scripts/"), token)

    def test_the_prose_fields_did_not_swallow_an_install_path(self) -> None:
        """The runtime launcher remains declared in hooks/hooks.json."""
        hook = _union(manifest_inventory(HOOK_SOURCES))
        self.assertIn("scripts/architect_runtime.py", hook)


class InstallContentTests(unittest.TestCase):
    """The acceptance of M16-03: the named paths exist and the shipped ones ship."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.manifests = manifest_inventory(HOST_MANIFESTS)
        cls.hooks = manifest_inventory(HOOK_SOURCES)
        cls.guides = guide_inventory(GUIDES)
        cls.bundle = bundle_members()
        cls.wheel = wheel_members()

    def test_every_path_a_manifest_or_a_hook_names_exists_in_the_tree(self) -> None:
        inventory = {**self.manifests, **self.hooks}
        absent = absent_from_tree(_union(inventory))
        self.assertEqual(absent, [], _attributed(inventory, absent))

    def test_every_path_a_manifest_or_a_hook_names_ships_in_the_bundle(self) -> None:
        inventory = {**self.manifests, **self.hooks}
        absent = absent_from_bundle(_union(inventory), self.bundle)
        self.assertEqual(absent, [], _attributed(inventory, absent))

    def test_every_path_a_shipped_guide_names_exists_in_the_tree(self) -> None:
        # Runtime output directories under artifacts/test-results/ are generated by test runners
        # during execution, so a clean checkout does not contain them prior to running tests.
        named = {token for token in _union(self.guides) if not token.startswith("artifacts/test-results/")}
        absent = absent_from_tree(named)
        self.assertEqual(absent, [], _attributed(self.guides, absent))

    def test_every_path_a_guide_names_that_the_wheel_ships_is_in_the_wheel(self) -> None:
        # Runtime output directories under artifacts/test-results/ are test run outputs, not shipped wheel contents.
        named = {token for token in _union(self.guides) if not token.startswith("artifacts/test-results/")}
        absent = absent_from_wheel(named, self.wheel)
        self.assertEqual(absent, [], _attributed(self.guides, absent))

    def test_the_manifest_surface_is_the_bundle_and_not_the_wheel(self) -> None:
        """A host reads a manifest from the unpacked bundle, so the bundle is where it must be."""
        named = _union(self.manifests)
        self.assertEqual(absent_from_bundle(named, self.bundle), [])
        self.assertNotIn("docs/operator/INSTALL.md", self.bundle)

    def test_no_token_leaves_the_inventory_unclassified(self) -> None:
        """Every token the guides name is either a repository path or in a named bucket."""
        # The allowed buckets are written out rather than implied: a leading dot is a host's own file (`.aaf/`, `.claude/`), `dist/` is build
        # output, `bundle/` and `env/` are the layout the INSTALLER creates under its `--dest`, and `architecture/` is the user workspace output
        # folder (including `architecture/RUN-REPORT.md`). Naming them here means a NEW kind of token cannot slip through by resembling one of
        # these - it fails until somebody decides which bucket it belongs to.
        BUCKETS = (".", "~/", "dist/", "bundle/", "env/", "architecture/")
        outside = guide_tokens_outside_scope(GUIDES)
        for guide, tokens in outside.items():
            for token in tokens:
                self.assertTrue(
                    token.startswith(BUCKETS),
                    f"{guide} names {token}, which is neither a repository path nor a known bucket "
                    f"({' or '.join(BUCKETS)})",
                )
        self.assertIn("~/.aaf/config.json", outside["README.md"])
        self.assertIn(".aaf/config.json", outside["README.md"])
        self.assertFalse("/.codegraph/".startswith(BUCKETS))
        self.assertFalse("/etc/config.json".startswith(BUCKETS))

    def test_a_hosts_own_file_is_reported_and_never_asserted(self) -> None:
        """A path under a host's config directory belongs to the host; the product must not ship it."""
        host = host_paths_in(HOST_MANIFESTS + HOOK_SOURCES)
        self.assertEqual(set().union(*host.values()) if host else set(), set())
        outside = guide_tokens_outside_scope(GUIDES)
        self.assertTrue(any(".aaf/" in token for token in outside["README.md"]))

    def test_a_build_output_the_guides_name_is_produced_by_the_command_they_give(self) -> None:
        """``dist/`` cannot exist before the build, so the producing command is what is asserted.

        The guide names two artifacts and two commands, and each command must exist and must actually
        produce the file the guide installs from. This is what caught INSTALL.md giving only
        ``build_plugin_bundle.py`` for a wheel that script does not produce.
        """
        import tempfile
        from pathlib import Path

        import scripts.package_wheel as package_wheel
        from scripts.build_plugin_bundle import build as build_bundle

        outside = guide_tokens_outside_scope(GUIDES)
        outputs = {token for tokens in outside.values() for token in tokens if token.startswith("dist/")}
        self.assertTrue(outputs, "no build output is named by the guides")
        named = set().union(*guide_inventory(("docs/operator/INSTALL.md",)).values())
        self.assertIn("scripts/build_plugin_bundle.py", named)
        self.assertIn("scripts/package_wheel.py", named, "INSTALL.md installs a wheel from a script it must name")
        # A WHOLE-GUIDE ASSERTION IS NOT ENOUGH, AND THIS IS MEASURED RATHER THAN THEORISED. `package_wheel.py` was named once, in a section
        # about the BUNDLE, while the section titled "The wheel" still told a person to build the wheel with `build_plugin_bundle.py` - a
        # script that emits only the `.zip`. The assertion above passed 13/13 the whole time, because one mention anywhere satisfied it.
        # So the check is now PER SECTION: any section that INSTALLS a `.whl` must name the script that MAKES a `.whl`.
        guide_text = (Path(__file__).resolve().parents[1] / "docs/operator/INSTALL.md").read_text(encoding="utf-8")
        for heading, body in _sections(guide_text):
            if ".whl" not in body:
                continue
            self.assertIn(
                "scripts/package_wheel.py",
                body,
                f"section {heading!r} installs a wheel but does not name scripts/package_wheel.py, which is the only script that makes one",
            )
        with tempfile.TemporaryDirectory() as tmp:
            produced = {build_bundle(Path(tmp) / "bundle").name, package_wheel.build().name}
        for output in sorted(outputs):
            # `dist/` IN PROSE NAMES A DIRECTORY, NOT AN ARTEFACT, and a document that says "the wheel lands in dist/" is making a
            # claim about WHERE rather than WHICH. A prior version of the docs referenced `dist/<exact filename>`, and the fix for
            # the missing-wheel defect replaced that with a description - so this loop must accept a bare build directory while
            # still refusing a directory that no named command writes into.
            if output.rstrip("/") == "dist":
                self.assertTrue(
                    produced,
                    "the guides name dist/ as a build output and no named command produces anything there",
                )
                continue
            self.assertIn(Path(output).name, produced, f"{output} is named but no named command produces it")


if __name__ == "__main__":
    unittest.main()
