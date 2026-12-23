#!/usr/bin/env python3
"""Prove that two builds of one revision produce identical artifacts (task M18-03).

Section 11.2 asks for "reproducibility check (two builds of one revision give the same
checksums)". This script is that check. It builds the bundle and the wheel **twice**, into two
separate output directories, and compares:

* the sha256 of each artifact against the other build of the same kind;
* the sha256 of every file *inside* each artifact, so a difference is named by path rather than
  reported as "the zips differ";
* the entry count and the `BUNDLE-MANIFEST.json` version of the bundle.

Both builders already write fixed timestamps and sorted entries, so a difference here means
something non-deterministic crept in - a clock, a directory walk order, or a file that is generated
during the build. That is exactly the defect this gate exists to find.

It builds into temporary directories and does not disturb `dist/`. It prints one line per artifact
and fails on the first difference, naming the file.

Usage::

    python scripts/check_reproducible_build.py
    python scripts/check_reproducible_build.py --keep     # leave both trees for inspection

Exit codes: 0 the two builds agree byte for byte, 1 they differ, 2 a build itself failed.
"""

from __future__ import annotations

import argparse
import hashlib
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_DIR = REPO_ROOT / "scripts"
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

ARTIFACTS = (
    ("bundle", "build_plugin_bundle.py", "*.zip"),
    ("wheel", "package_wheel.py", "*.whl"),
)


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def member_digests(artifact: Path) -> dict[str, str]:
    """Every entry's digest, read from the archive itself: a difference then has a file name."""
    with zipfile.ZipFile(artifact) as archive:
        return {name: hashlib.sha256(archive.read(name)).hexdigest() for name in sorted(archive.namelist())}


def build_once(script: str, out_dir: Path) -> Path:
    """Run one builder into its own output directory and return the single artifact it wrote."""
    out_dir.mkdir(parents=True, exist_ok=True)
    completed = subprocess.run(
        [sys.executable, str(SCRIPT_DIR / script), "--out", str(out_dir)],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if completed.returncode != 0:
        raise BuildFailed(f"{script} failed (exit {completed.returncode}): {completed.stderr.strip()[:800]}")
    produced = sorted(out_dir.glob("*"), key=lambda item: item.stat().st_mtime)
    artifacts = [item for item in produced if item.is_file() and item.suffix in {".zip", ".whl"}]
    if len(artifacts) != 1:
        raise BuildFailed(f"{script} produced {len(artifacts)} artifact(s) in {out_dir}, expected exactly one")
    return artifacts[0]


class BuildFailed(Exception):
    """A builder returned non-zero or wrote an unexpected number of artifacts."""


def compare(kind: str, first: Path, second: Path) -> list[str]:
    """Every difference between the two builds of one artifact kind, named by path."""
    problems: list[str] = []
    if sha256_of(first) != sha256_of(second):
        problems.append(f"{kind}: the two builds differ as files ({sha256_of(first)[:16]} vs {sha256_of(second)[:16]})")
    left = member_digests(first)
    right = member_digests(second)
    only_left = sorted(set(left) - set(right))
    only_right = sorted(set(right) - set(left))
    differing = sorted(name for name in set(left) & set(right) if left[name] != right[name])
    if only_left:
        problems.append(f"{kind}: {len(only_left)} entry(ies) only in build 1, e.g. {only_left[:3]}")
    if only_right:
        problems.append(f"{kind}: {len(only_right)} entry(ies) only in build 2, e.g. {only_right[:3]}")
    if differing:
        problems.append(f"{kind}: {len(differing)} entry(ies) differ, e.g. {differing[:3]}")
    if not problems:
        print(f"  ok   {kind}: {first.name} files={len(left)} bytes={first.stat().st_size} sha256={sha256_of(first)}")
    return problems


def bundle_version(bundle: Path) -> str:
    import json

    with zipfile.ZipFile(bundle) as archive:
        return str(json.loads(archive.read("BUNDLE-MANIFEST.json").decode("utf-8")).get("version", ""))


def run(keep_dir: Path | None) -> int:
    """Build twice, compare, and report. ``keep_dir`` copies build 1 there before the temp tree goes."""
    with tempfile.TemporaryDirectory() as name:
        root = Path(name)
        try:
            pairs = []
            for kind, script, _ in ARTIFACTS:
                first = build_once(script, root / f"{kind}-1")
                second = build_once(script, root / f"{kind}-2")
                pairs.append((kind, first, second))
        except BuildFailed as failure:
            print(f"REPRODUCIBLE_BUILD=FAIL {failure}", file=sys.stderr)
            return 2
        problems: list[str] = []
        for kind, first, second in pairs:
            problems.extend(compare(kind, first, second))
        if problems:
            for problem in problems:
                print(f"REPRODUCIBLE_BUILD=DIFFERENCE {problem}", file=sys.stderr)
            print(
                f"REPRODUCIBLE_BUILD=FAIL {len(problems)} difference(s) between two builds of one revision",
                file=sys.stderr,
            )
            return 1
        bundle = pairs[0][1]
        print(f"REPRODUCIBLE_BUILD=PASS version={bundle_version(bundle)} artifacts={len(pairs)}")
        if keep_dir is not None:
            keep_dir.mkdir(parents=True, exist_ok=True)
            for _, first, _ in pairs:
                (keep_dir / first.name).write_bytes(first.read_bytes())
            print(f"REPRODUCIBLE_BUILD=KEPT {keep_dir}")
        return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Two builds of one revision must give identical checksums.")
    parser.add_argument("--keep", type=Path, default=None, help="copy the first build's artifacts here before exit")
    args = parser.parse_args(argv)
    return run(args.keep)


if __name__ == "__main__":
    sys.exit(main())
