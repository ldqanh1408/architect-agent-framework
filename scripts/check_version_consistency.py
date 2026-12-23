#!/usr/bin/env python3
"""Fail when any place SPEC_17 A-14, V1_VERSIONING.md, or release section 11.3 names disagrees with ``VERSION``.

ONE SOURCE, ``VERSION``. The reconciled places this gate reads:

1. ``pyproject.toml``                         ``[project].version``
2. ``.claude-plugin/plugin.json``             ``version``
3. ``.codex-plugin/plugin.json``              ``version``
4. ``BUNDLE-MANIFEST.json``                   ``version`` (built zip when present, else ``pyproject.toml``)
5. ``architect_framework/__init__.py``        ``__version__`` and module docstring
6. ``scripts/architect_runtime.py``           module docstring
7. ``architect_framework/interfaces/cli/main.py`` module docstring
8. ``install.py``                             ``ENGINE_VERSION``
9. ``integrations/dsh/package.json``          ``version``
10. ``landing/site-data.json``                ``version`` and ``binding.product_version``
11. ``landing/metadata.json``                 ``version`` and ``SoftwareApplication.softwareVersion``
12. ``landing/assets/og.json`` / ``og.png``   ``rendered_version`` and matching PNG sha256
13. ``landing/index.html``                    ``softwareVersion``, ``#version``, and ``#footer-version``
14. ``landing/version.json``                  ``version`` (checked whenever generated file exists on disk)
15. ``README.md``                             the release heading in ``README.md``
16. ``CHANGELOG.md``                          the newest heading in ``CHANGELOG.md``

Usage::

    python scripts/check_version_consistency.py
    python scripts/check_version_consistency.py --json

Exit codes: 0 every place carries the ``VERSION`` value, 1 at least one place disagrees or is absent.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import tomllib
import zipfile
from pathlib import Path
from typing import Any, Callable


REPO_ROOT = Path(__file__).resolve().parents[1]
VERSION_NAME = "VERSION"
CHANGELOG_NAME = "CHANGELOG.md"
README_NAME = "README.md"
BUNDLE_MANIFEST_NAME = "BUNDLE-MANIFEST.json"
LANDING_DATA = "landing/site-data.json"
LANDING_METADATA = "landing/metadata.json"
LANDING_INDEX = "landing/index.html"
LANDING_OG_JSON = "landing/assets/og.json"
LANDING_OG_PNG = "landing/assets/og.png"
LANDING_VERSION_JSON = "landing/version.json"
CLAUDE_MANIFEST = ".claude-plugin/plugin.json"
CODEX_MANIFEST = ".codex-plugin/plugin.json"
DSH_PACKAGE_JSON = "integrations/dsh/package.json"
PACKAGE_INIT = "architect_framework/__init__.py"
RUNTIME_SCRIPT = "scripts/architect_runtime.py"
CLI_MAIN = "architect_framework/interfaces/cli/main.py"
INSTALL_SCRIPT = "install.py"

# A release version in strict SemVer form, e.g. `1.0.0` or `1.0.0-rc.1`.
_SEMVER = re.compile(
    r"\d+\.\d+\.\d+(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
)


def _read(relative: str) -> Path:
    path = REPO_ROOT / relative
    if not path.is_file():
        raise FileNotFoundError(f"version site {relative} is not in the tree")
    return path


def read_version() -> str:
    """The one source. A missing or malformed VERSION is refused before anything is compared."""
    text = _read(VERSION_NAME).read_text(encoding="utf-8-sig").strip()
    if not _SEMVER.fullmatch(text):
        raise ValueError(f"{VERSION_NAME} does not hold a version, it holds {text!r}")
    return text


def check_pyproject(version: str) -> dict[str, str]:
    document = tomllib.loads(_read("pyproject.toml").read_text(encoding="utf-8"))
    found = str((document.get("project") or {}).get("version", ""))
    return {"place": "pyproject.toml [project].version", "found": found, "expected": version}


def check_plugin_manifest(relative: str, version: str) -> dict[str, str]:
    document = json.loads(_read(relative).read_text(encoding="utf-8"))
    return {"place": f"{relative} version", "found": str(document.get("version", "")), "expected": version}


def check_bundle_manifest(version: str) -> dict[str, str]:
    """The built bundle's own manifest when one exists, so the artefact is what is checked."""
    built = sorted((REPO_ROOT / "dist").glob("*-plugin-*.zip"), key=lambda item: item.stat().st_mtime)
    if built:
        with zipfile.ZipFile(built[-1]) as archive:
            manifest = json.loads(archive.read(BUNDLE_MANIFEST_NAME).decode("utf-8"))
        return {
            "place": f"{built[-1].name} {BUNDLE_MANIFEST_NAME} version",
            "found": str(manifest.get("version", "")),
            "expected": version,
        }
    project = tomllib.loads(_read("pyproject.toml").read_text(encoding="utf-8"))["project"]
    built_version = str(project["version"])
    return {
        "place": f"{BUNDLE_MANIFEST_NAME} version (no built bundle; the build copies pyproject)",
        "found": built_version,
        "expected": version,
    }


def _docstring_version(text: str) -> str:
    head = "\n".join(text.splitlines()[:12])
    match = re.search(rf"\bv({_SEMVER.pattern})", head)
    return match.group(1) if match else ""


def check_package_init(version: str) -> list[dict[str, str]]:
    text = _read(PACKAGE_INIT).read_text(encoding="utf-8")
    dunder_match = re.search(r'^__version__\s*=\s*"([^"]*)"', text, re.MULTILINE)
    dunder = dunder_match.group(1) if dunder_match else ""
    doc_ver = _docstring_version(text)
    return [
        {"place": f"{PACKAGE_INIT} __version__", "found": dunder or "<absent>", "expected": version},
        {"place": f"{PACKAGE_INIT} docstring", "found": doc_ver or "<absent>", "expected": version},
    ]


def check_docstring_site(relative: str, version: str) -> dict[str, str]:
    text = _read(relative).read_text(encoding="utf-8")
    found = _docstring_version(text)
    return {"place": f"{relative} docstring", "found": found or "<absent>", "expected": version}


def check_install_py(version: str) -> dict[str, str]:
    text = _read(INSTALL_SCRIPT).read_text(encoding="utf-8")
    match = re.search(r'^ENGINE_VERSION\s*=\s*"([^"]*)"', text, re.MULTILINE)
    found = match.group(1) if match else ""
    return {"place": f"{INSTALL_SCRIPT} ENGINE_VERSION", "found": found or "<absent>", "expected": version}


def check_landing_data(version: str) -> list[dict[str, str]]:
    document = json.loads(_read(LANDING_DATA).read_text(encoding="utf-8"))
    binding = document.get("binding") or {}
    return [
        {"place": f"{LANDING_DATA} version", "found": str(document.get("version", "")), "expected": version},
        {
            "place": f"{LANDING_DATA} binding.product_version",
            "found": str(binding.get("product_version", "")),
            "expected": version,
        },
    ]


def _software_version_from_graph(graph: Any) -> str:
    if not isinstance(graph, list):
        return ""
    for node in graph:
        if isinstance(node, dict) and node.get("@type") == "SoftwareApplication":
            return str(node.get("softwareVersion", ""))
    return ""


def check_landing_metadata(version: str) -> list[dict[str, str]]:
    document = json.loads(_read(LANDING_METADATA).read_text(encoding="utf-8"))
    sw_ver = _software_version_from_graph((document.get("structured_data") or {}).get("@graph"))
    return [
        {"place": f"{LANDING_METADATA} version", "found": str(document.get("version", "")), "expected": version},
        {"place": f"{LANDING_METADATA} softwareVersion", "found": sw_ver or "<absent>", "expected": version},
    ]


def check_landing_og(version: str) -> list[dict[str, str]]:
    sidecar = json.loads(_read(LANDING_OG_JSON).read_text(encoding="utf-8"))
    checks = [
        {
            "place": f"{LANDING_OG_JSON} rendered_version",
            "found": str(sidecar.get("rendered_version", "")),
            "expected": version,
        }
    ]
    png_path = _read(LANDING_OG_PNG)
    png_digest = hashlib.sha256(png_path.read_bytes()).hexdigest()
    checks.append(
        {
            "place": f"{LANDING_OG_JSON} sha256",
            "found": str(sidecar.get("sha256", "")),
            "expected": png_digest,
        }
    )
    return checks


def _span_version(html: str, span_id: str) -> str:
    match = re.search(rf'<span\b[^>]*\bid="{re.escape(span_id)}"[^>]*>([^<]*)</span>', html)
    if not match:
        return ""
    return match.group(1).strip().lstrip("v")


def check_landing_index(version: str) -> list[dict[str, str]]:
    html = _read(LANDING_INDEX).read_text(encoding="utf-8")
    ld_match = re.search(r'<script type="application/ld\+json">\s*(\{.*?\})\s*</script>', html, re.DOTALL)
    sw_ver = ""
    if ld_match:
        sw_ver = _software_version_from_graph(json.loads(ld_match.group(1)).get("@graph"))
    return [
        {"place": f"{LANDING_INDEX} softwareVersion", "found": sw_ver or "<absent>", "expected": version},
        {"place": f"{LANDING_INDEX} #version", "found": _span_version(html, "version") or "<absent>", "expected": version},
        {
            "place": f"{LANDING_INDEX} #footer-version",
            "found": _span_version(html, "footer-version") or "<absent>",
            "expected": version,
        },
    ]


def check_optional_landing_version_json(version: str) -> list[dict[str, str]]:
    path = REPO_ROOT / LANDING_VERSION_JSON
    if not path.is_file():
        return []
    document = json.loads(path.read_text(encoding="utf-8"))
    return [
        {"place": f"{LANDING_VERSION_JSON} version", "found": str(document.get("version", "")), "expected": version}
    ]


def check_readme(version: str) -> dict[str, str]:
    """The release the README announces: the first heading that carries a version."""
    heading = ""
    for line in _read(README_NAME).read_text(encoding="utf-8").splitlines():
        if line.startswith("#") and _SEMVER.search(line):
            heading = line.lstrip("#").strip()
            break
    match = _SEMVER.search(heading) if heading else None
    found = match.group(0) if match else ""
    return {"place": f"{README_NAME} release heading", "found": found or "<absent>", "expected": version}


def check_changelog(version: str) -> dict[str, str]:
    """The newest heading: a changelog whose top entry is not this release documents another one."""
    heading = ""
    for line in _read(CHANGELOG_NAME).read_text(encoding="utf-8").splitlines():
        if line.startswith("#"):
            heading = line.lstrip("#").strip()
            break
    match = _SEMVER.search(heading) if heading else None
    found = match.group(0) if match else ""
    return {"place": f"{CHANGELOG_NAME} newest heading", "found": found or "<absent>", "expected": version}


def collect(version: str) -> list[dict[str, str]]:
    """Every place the gate reads, in the order of the module docstring."""
    has_landing = (REPO_ROOT / "landing").is_dir()
    probes: list[Callable[[], dict[str, str] | list[dict[str, str]]]] = [
        lambda: check_pyproject(version),
        lambda: check_plugin_manifest(CLAUDE_MANIFEST, version),
        lambda: check_plugin_manifest(CODEX_MANIFEST, version),
        lambda: check_bundle_manifest(version),
        lambda: check_package_init(version),
        lambda: check_docstring_site(RUNTIME_SCRIPT, version),
        lambda: check_docstring_site(CLI_MAIN, version),
        lambda: check_install_py(version),
        lambda: check_plugin_manifest(DSH_PACKAGE_JSON, version),
        lambda: check_readme(version),
    ]
    if (REPO_ROOT / CHANGELOG_NAME).is_file():
        probes.append(lambda: check_changelog(version))
    if has_landing:
        probes[9:9] = [
            lambda: check_landing_data(version),
            lambda: check_landing_metadata(version),
            lambda: check_landing_og(version),
            lambda: check_landing_index(version),
            lambda: check_optional_landing_version_json(version),
        ]
    checks: list[dict[str, str]] = []
    for probe in probes:
        try:
            result = probe()
        except FileNotFoundError as error:
            checks.append({"place": str(error), "found": "<absent>", "expected": version})
            continue
        except (json.JSONDecodeError, KeyError, zipfile.BadZipFile, tomllib.TOMLDecodeError) as error:
            checks.append(
                {"place": f"an unreadable place ({type(error).__name__})", "found": "<unreadable>", "expected": version}
            )
            continue
        checks.extend(result if isinstance(result, list) else [result])
    return checks


def disagreements(checks: list[dict[str, str]]) -> list[dict[str, str]]:
    return [check for check in checks if check["found"] != check["expected"]]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Every reconciled version site must carry VERSION.")
    parser.add_argument("--json", action="store_true", help="print one JSON document instead of lines")
    args = parser.parse_args(argv)
    try:
        version = read_version()
        checks = collect(version)
    except (FileNotFoundError, ValueError, KeyError) as error:
        print(f"VERSION_CONSISTENCY=FAIL {error}", file=sys.stderr)
        return 1
    except (json.JSONDecodeError, zipfile.BadZipFile, tomllib.TOMLDecodeError) as error:
        print(f"VERSION_CONSISTENCY=FAIL a version site could not be read: {error}", file=sys.stderr)
        return 1
    bad = disagreements(checks)
    if args.json:
        print(json.dumps({"version": version, "places": checks, "disagreements": bad}, indent=2))
        return 1 if bad else 0
    for check in checks:
        mark = "ok  " if check["found"] == check["expected"] else "FAIL"
        print(f"  {mark} {check['place']}: {check['found'] or '<empty>'} (VERSION is {check['expected']})")
    if bad:
        print(f"VERSION_CONSISTENCY=FAIL {len(bad)} of {len(checks)} place(s) disagree with {VERSION_NAME}={version}")
        return 1
    print(f"VERSION_CONSISTENCY=PASS places={len(checks)} version={version}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
