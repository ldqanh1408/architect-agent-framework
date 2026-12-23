#!/usr/bin/env python3
"""Write an evidence manifest with SHA-256 checksums for a gate-set output folder (M6-07)."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import sys
from pathlib import Path

MANIFEST_NAME = "evidence-manifest.json"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_manifest(folder: Path) -> dict:
    files = sorted(p for p in folder.rglob("*") if p.is_file() and p.name != MANIFEST_NAME)
    summary_path = folder / "summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.exists() else None
    return {
        "schema": "aaf-evidence-manifest/v1",
        "platform": platform.platform(),
        "python": platform.python_version(),
        "gate_set_summary": summary,
        "files": [
            {"path": p.relative_to(folder).as_posix(), "sha256": _sha256(p), "bytes": p.stat().st_size} for p in files
        ],
    }


def verify_manifest(folder: Path) -> list[str]:
    manifest = json.loads((folder / MANIFEST_NAME).read_text(encoding="utf-8"))
    problems = []
    for entry in manifest["files"]:
        target = folder / entry["path"]
        if not target.is_file():
            problems.append(f"missing: {entry['path']}")
        elif _sha256(target) != entry["sha256"]:
            problems.append(f"checksum differs: {entry['path']}")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--verify", action="store_true", help="check an existing manifest instead of writing one")
    args = parser.parse_args(argv)
    if args.verify:
        problems = verify_manifest(args.folder)
        print("EVIDENCE_MANIFEST=" + ("FAIL" if problems else "PASS"))
        for line in problems:
            print(line)
        return 1 if problems else 0
    manifest = build_manifest(args.folder)
    (args.folder / MANIFEST_NAME).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"EVIDENCE_MANIFEST=WRITTEN files={len(manifest['files'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
