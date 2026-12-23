"""Build a deterministic wheel using pyproject.toml metadata and [tool.aaf.package] layout.

No package name, version, runtime dependency, or payload directory is duplicated
in this script. pyproject.toml is the sole authority for distribution metadata
and wheel payload layout.

The walk is pruned and a residual scan fails closed *before* the wheel is written:
a nested VCS directory, workspace state, developer environment file, compiled
cache or docs-only tree must never reach the distribution.
"""

from __future__ import annotations

import base64
import csv
import hashlib
import io
import os
import re
import sys
import time
import tomllib
import zipfile
from email.message import Message
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DIST_DIR = REPO_ROOT / "dist"
DEFAULT_ZIP_STAMP = (2026, 1, 1, 0, 0, 0)

# Hard exclusions enforced by the packager itself, independently of the layout
# contract. They are pruned from the walk and then re-checked on the final
# selection; a hit raises before the wheel file is created.
FORBIDDEN_PAYLOAD_PARTS = frozenset(
    {
        ".git",
        ".aaf",
        ".aaf-legacy-v4",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".omc",
        ".dsh",
        ".claude-plugin",
        ".codex-plugin",
        "node_modules",
        "console",
        "console_attested.py",
        "console_commands.py",
        "console_composition.py",
    }
)
FORBIDDEN_PAYLOAD_SUFFIXES = frozenset({".pyc", ".pyo", ".orig", ".rej"})
FORBIDDEN_PAYLOAD_NAMES = frozenset({".env", ".DS_Store", "Thumbs.db"})
FORBIDDEN_TOP_LEVEL_DIRS = frozenset({"docs", "tests", "artifacts", "dist"})
FORBIDDEN_PATH_FRAGMENTS = ("free-plugin-v14",)
REQUIRED_ROOT_FILES = {
    "architect_framework": "architect_framework/__init__.py",
    "contracts": "contracts/index.yml",
    "exported_skills": "exported_skills/_shared",
}


def _read_metadata() -> tuple[dict[str, Any], dict[str, Any]]:
    project_doc = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    project = project_doc.get("project")
    if not isinstance(project, dict):
        raise ValueError("pyproject.toml must define [project]")
    layout = project_doc.get("tool", {}).get("aaf", {}).get("package")
    if not isinstance(layout, dict) or not all(
        isinstance(layout.get(key), list)
        for key in ("python_package_roots", "runtime_data_roots", "excluded_path_parts", "excluded_suffixes")
    ):
        raise ValueError("pyproject.toml must define [tool.aaf.package] layout")
    return project, layout


def _record_hash(data: bytes) -> str:
    digest = hashlib.sha256(data).digest()
    return "sha256=" + base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def _safe_rel(path: Path, root: Path) -> str:
    resolved = path.resolve(strict=True)
    resolved.relative_to(root.resolve(strict=True))
    return path.relative_to(REPO_ROOT).as_posix()


def _forbidden_reason(rel: str) -> str | None:
    """Return a human reason when a would-be payload path must not ship."""
    parts = Path(rel).parts
    if not parts:
        return "empty payload path"
    if parts[0] in FORBIDDEN_TOP_LEVEL_DIRS:
        return f"top-level development directory {parts[0]!r}"
    for part in parts:
        if part in FORBIDDEN_PAYLOAD_PARTS or part.startswith(".aaf"):
            return f"forbidden path part {part!r}"
    if Path(rel).suffix in FORBIDDEN_PAYLOAD_SUFFIXES:
        return f"forbidden suffix {Path(rel).suffix!r}"
    name = Path(rel).name
    if name in FORBIDDEN_PAYLOAD_NAMES or name.startswith(".env."):
        return f"forbidden developer file {name!r}"
    for fragment in FORBIDDEN_PATH_FRAGMENTS:
        if fragment in rel:
            return f"forbidden reference-tree fragment {fragment!r}"
    return None


def _assert_packaged_surface(selected: dict[str, bytes], roots: list[str]) -> None:
    """Fail closed if a forbidden path could enter the wheel."""
    offenders = {rel: reason for rel in selected if (reason := _forbidden_reason(rel))}
    if offenders:
        detail = ", ".join(f"{rel} ({reason})" for rel, reason in sorted(offenders.items())[:10])
        raise ValueError(f"Refusing to build wheel: forbidden payload would be packaged: {detail}")
    for root_name in roots:
        required = REQUIRED_ROOT_FILES.get(root_name)
        if required and not any(rel == required or rel.startswith(required + "/") for rel in selected):
            raise ValueError(
                f"Refusing to build wheel: runtime payload root {root_name!r} is empty or missing {required!r}"
            )


def _payload_files(project: dict[str, Any], layout: dict[str, Any]) -> dict[str, bytes]:
    excluded_parts = set(layout["excluded_path_parts"]) | FORBIDDEN_PAYLOAD_PARTS
    excluded_suffixes = set(layout["excluded_suffixes"]) | FORBIDDEN_PAYLOAD_SUFFIXES
    roots = [*layout["python_package_roots"], *layout["runtime_data_roots"]]
    selected: dict[str, bytes] = {}
    for root_name in roots:
        root = (REPO_ROOT / root_name).resolve(strict=True)
        if not root.is_dir():
            raise ValueError(f"Package root is not a directory: {root_name}")
        # Prune the walk itself so a nested repository is never even read.
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            dirnames[:] = sorted(
                name for name in dirnames if name not in excluded_parts and not name.startswith(".aaf")
            )
            for filename in sorted(filenames):
                path = Path(dirpath) / filename
                rel = _safe_rel(path, root)
                rel_path = Path(rel)
                if any(part in excluded_parts for part in rel_path.parts):
                    continue
                if rel_path.suffix in excluded_suffixes:
                    continue
                if filename in FORBIDDEN_PAYLOAD_NAMES or filename.startswith(".env."):
                    continue
                if rel in selected:
                    raise ValueError(f"Duplicate package payload path: {rel}")
                selected[rel] = path.read_bytes()
    if not selected:
        raise ValueError("Package layout produced an empty payload")
    _assert_packaged_surface(selected, roots)
    return selected


def _distribution_metadata(project: dict[str, Any]) -> bytes:
    message = Message()
    message["Metadata-Version"] = "2.3"
    message["Name"] = str(project["name"])
    message["Version"] = str(project["version"])
    message["Summary"] = str(project.get("description", ""))
    message["Requires-Python"] = str(project.get("requires-python", ">=3.12"))
    for author in project.get("authors", []):
        if author.get("name"):
            message["Author"] = author["name"]
        if author.get("email"):
            message["Author-email"] = author["email"]
    license_value = project.get("license")
    if isinstance(license_value, dict) and license_value.get("text"):
        message["License"] = license_value["text"]
    elif isinstance(license_value, str):
        message["License"] = license_value
    for classifier in project.get("classifiers", []):
        message["Classifier"] = classifier
    for dependency in project.get("dependencies", []):
        message["Requires-Dist"] = dependency
    for extra, dependencies in project.get("optional-dependencies", {}).items():
        for dependency in dependencies:
            message["Requires-Dist"] = f'{dependency}; extra == "{extra}"'
    return message.as_bytes(policy=__import__("email.policy").policy.default)


def zip_stamp() -> tuple[int, int, int, int, int, int]:
    """Return deterministic ZIP date_time tuple from SOURCE_DATE_EPOCH or DEFAULT_ZIP_STAMP."""
    raw = os.environ.get("SOURCE_DATE_EPOCH", "").strip()
    if not raw:
        return DEFAULT_ZIP_STAMP
    try:
        epoch = int(raw)
    except ValueError as exc:
        raise ValueError(f"SOURCE_DATE_EPOCH must be an integer Unix timestamp, got {raw!r}") from exc
    utc = time.gmtime(epoch)
    stamp = (utc.tm_year, utc.tm_mon, utc.tm_mday, utc.tm_hour, utc.tm_min, utc.tm_sec)
    if stamp[0] < 1980:
        raise ValueError(f"SOURCE_DATE_EPOCH={raw!r} resolves before ZIP minimum year 1980")
    return stamp


def verify_exported_skills_discovery(selected: dict[str, bytes], repo_root: Path | None = None) -> dict[str, Any]:
    """Verify bundled exported_skills passes discovery with zero rejections and return shared-content digests."""
    root = (repo_root or REPO_ROOT).resolve()
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from architect_framework.infrastructure.skills.root_discovery import discover

    result = discover(root / "exported_skills", root)
    rejected = result.get("rejected") or []
    if rejected:
        first = rejected[0]
        raise ValueError(
            f"Refusing to package: exported_skills discovery rejected {len(rejected)} leaf(s), "
            f"first: {first.get('rel_path', '')} ({first.get('code', '')}: {first.get('message', '')})"
        )
    counts = dict(result.get("counts") or {})
    if int(counts.get("domain", 0)) <= 0 or int(counts.get("task", 0)) <= 0:
        raise ValueError(f"Refusing to package: exported_skills discovery counts invalid: {counts}")
    shared_digests = {
        rel: hashlib.sha256(data).hexdigest()
        for rel, data in sorted(selected.items())
        if rel.startswith("exported_skills/_shared/")
    }
    if not shared_digests:
        raise ValueError("Refusing to package: exported_skills/_shared/ produced zero shared-content digests")
    return {"counts": counts, "shared_content_digests": shared_digests}


def build(out_dir: Path | None = None) -> Path:
    project, layout = _read_metadata()
    stamp = zip_stamp()
    name = re.sub(r"[-_.]+", "_", str(project["name"]))
    version = str(project["version"])
    dist_info = f"{name}-{version}.dist-info"
    wheel_name = f"{name}-{version}-py3-none-any.whl"
    target_dir = Path(out_dir) if out_dir is not None else DIST_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / wheel_name

    payload = _payload_files(project, layout)
    verify_exported_skills_discovery(payload)
    metadata = _distribution_metadata(project)
    wheel_info = (
        "Wheel-Version: 1.0\nGenerator: architect-pyproject-package\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
    ).encode("utf-8")
    scripts = project.get("scripts", {})
    entry_points = "[console_scripts]\n" + "".join(f"{key} = {value}\n" for key, value in sorted(scripts.items()))
    payload[f"{dist_info}/METADATA"] = metadata
    payload[f"{dist_info}/WHEEL"] = wheel_info
    payload[f"{dist_info}/entry_points.txt"] = entry_points.encode("utf-8")
    for license_name in ("LICENSE", "NOTICE"):
        license_path = REPO_ROOT / license_name
        if not license_path.is_file():
            raise FileNotFoundError(f"Required release legal file is missing: {license_name}")
        payload[f"{dist_info}/licenses/{license_name}"] = license_path.read_bytes()

    records: list[tuple[str, str, int]] = []
    tmp = target.with_suffix(target.suffix + ".tmp")
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for rel, data in sorted(payload.items()):
            info = zipfile.ZipInfo(rel, stamp)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data)
            records.append((rel, _record_hash(data), len(data)))
        output = io.StringIO(newline="")
        writer = csv.writer(output, lineterminator="\n")
        for record in records:
            writer.writerow(record)
        writer.writerow([f"{dist_info}/RECORD", "", ""])
        info = zipfile.ZipInfo(f"{dist_info}/RECORD", stamp)
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = 0o100644 << 16
        archive.writestr(info, output.getvalue().encode("utf-8"))
    tmp.replace(target)
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    target.with_suffix(target.suffix + ".sha256").write_text(f"{digest}  {target.name}\n", encoding="utf-8")
    print(
        f"WHEEL_BUILD=PASS name={target.name} payload_files={len(records)} bytes={target.stat().st_size} sha256={digest}"
    )
    return target


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Build the deterministic wheel.")
    parser.add_argument("--out", type=Path, default=None, help="output directory (default: dist/)")
    build(parser.parse_args().out)
