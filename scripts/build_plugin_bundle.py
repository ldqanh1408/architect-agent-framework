"""Build the plugin bundle (D-15, task M6-01, SPEC_17 S17.2 A-22).

The bundle is the primary distributable: a zip whose root is the plugin root (host manifests, hooks,
commands, agents, the MCP configuration, the launcher, the runtime package, contracts, skills, frames,
and the operator documents). The bundle roots and files live here; exclusions come from pyproject.toml
``[tool.aaf.package]``. The build is deterministic (sorted entries, fixed timestamps) and carries
``BUNDLE-MANIFEST.json`` with the sha256 of every other file. A forbidden path fails the build before
the archive is written.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import zipfile
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from package_wheel import (  # noqa: E402
    DEFAULT_ZIP_STAMP,
    DIST_DIR,
    FORBIDDEN_PAYLOAD_NAMES,
    FORBIDDEN_PAYLOAD_PARTS,
    FORBIDDEN_PAYLOAD_SUFFIXES,
    FORBIDDEN_TOP_LEVEL_DIRS,
    REPO_ROOT,
    _read_metadata,
    verify_exported_skills_discovery,
    zip_stamp,
)

MANIFEST_NAME = "BUNDLE-MANIFEST.json"
HOST_MANIFEST_DIRS = frozenset({".claude-plugin", ".codex-plugin"})
_STAMP = DEFAULT_ZIP_STAMP
BUNDLE_ROOTS: tuple[str, ...] = (
    "architect_framework",
    "contracts",
    "exported_skills",
    "agents",
    "commands",
    "hooks",
    ".claude-plugin",
    ".codex-plugin",
)
BUNDLE_FILES: tuple[str, ...] = (
    ".mcp.json",
    "codex.mcp.json",
    "LICENSE",
    "NOTICE",
    "scripts/architect_runtime.py",
    "VERSION",
    "integrations/dsh/package.json",
    "integrations/dsh/cordis.patch.yml",
    "integrations/dsh/lib/index.js",
)
BUNDLE_OPERATOR_DOCS: tuple[str, ...] = (
    "README.md",
    "ONBOARDING.md",
)


def _forbidden(rel: str) -> str | None:
    parts = Path(rel).parts
    if parts[0] in FORBIDDEN_TOP_LEVEL_DIRS or rel.startswith("docs/"):
        return f"development directory {parts[0]!r}"
    for part in parts:
        if (part in FORBIDDEN_PAYLOAD_PARTS and part not in HOST_MANIFEST_DIRS) or part.startswith(".aaf"):
            return f"forbidden path part {part!r}"
    name = Path(rel).name
    if Path(rel).suffix in (*FORBIDDEN_PAYLOAD_SUFFIXES, ".test") or name in FORBIDDEN_PAYLOAD_NAMES or name.startswith(".env."):
        return f"forbidden file {name!r}"
    if parts[0] == "scripts" and rel != "scripts/architect_runtime.py":
        return "dev-only script"
    return None


def _selected(layout: dict) -> dict[str, bytes]:
    excluded_parts = set(layout["excluded_path_parts"]) | (set(FORBIDDEN_PAYLOAD_PARTS) - HOST_MANIFEST_DIRS)
    excluded_suffixes = set(layout["excluded_suffixes"]) | set(FORBIDDEN_PAYLOAD_SUFFIXES)
    selected: dict[str, bytes] = {}
    for root_name in BUNDLE_ROOTS:
        root = REPO_ROOT / root_name
        if not root.is_dir():
            raise ValueError(f"Bundle root is not a directory: {root_name}")
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            dirnames[:] = sorted(d for d in dirnames if d not in excluded_parts and not d.startswith(".aaf"))
            for filename in sorted(filenames):
                path = Path(dirpath) / filename
                if (
                    path.suffix in excluded_suffixes
                    or excluded_parts & set(path.relative_to(REPO_ROOT).parts)
                    or filename in FORBIDDEN_PAYLOAD_NAMES
                    or filename.startswith(".env.")
                ):
                    continue
                selected[path.relative_to(REPO_ROOT).as_posix()] = path.read_bytes()
    for relative in [*BUNDLE_FILES, *BUNDLE_OPERATOR_DOCS]:
        path = REPO_ROOT / relative
        if not path.is_file():
            raise ValueError(f"Bundle file named by the layout does not exist: {relative}")
        selected[relative] = path.read_bytes()
    offenders = {rel: reason for rel in selected if (reason := _forbidden(rel))}
    if offenders:
        detail = ", ".join(f"{rel} ({reason})" for rel, reason in sorted(offenders.items())[:10])
        raise ValueError(f"Refusing to build the bundle: forbidden content would ship: {detail}")
    return selected


def build(out_dir: Path | None = None) -> Path:
    project, layout = _read_metadata()
    stamp = zip_stamp()
    version = str(project["version"])
    if (REPO_ROOT / "VERSION").read_text(encoding="utf-8").strip() != version:
        raise ValueError(f"VERSION does not carry the pyproject version {version}")
    selected = _selected(layout)
    discovery = verify_exported_skills_discovery(selected)
    manifest = {
        "schema_version": "aaf-bundle-manifest/v1",
        "name": str(project["name"]),
        "version": version,
        "files": {rel: hashlib.sha256(data).hexdigest() for rel, data in sorted(selected.items())},
        "exported_skills_discovery": discovery["counts"],
        "shared_content_digests": discovery["shared_content_digests"],
    }
    selected[MANIFEST_NAME] = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8")
    target_dir = Path(out_dir) if out_dir is not None else DIST_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{re.sub(r'[-_.]+', '-', str(project['name']))}-plugin-{version}.zip"
    tmp = target.with_suffix(".zip.tmp")
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for rel, data in sorted(selected.items()):
            info = zipfile.ZipInfo(rel, stamp)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data)
    tmp.replace(target)
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    target.with_suffix(".zip.sha256").write_text(f"{digest}  {target.name}\n", encoding="utf-8")
    print(f"BUNDLE_BUILD=PASS name={target.name} files={len(selected)} bytes={target.stat().st_size} sha256={digest}")
    return target


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Build the deterministic plugin bundle.")
    parser.add_argument("--out", type=Path, default=None, help="output directory (default: dist/)")
    build(parser.parse_args().out)
