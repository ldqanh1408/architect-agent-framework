#!/usr/bin/env python3
"""Generate and drift-check the root NOTICE file from BOM.json, pyproject.toml, and package.json (SPEC_20 S20.2)."""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
import tomllib
from collections import defaultdict
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]

_FONT_LINES = (
    "- Lexend: Copyright 2018 The Lexend Project Authors (https://github.com/googlefonts/lexend)",
    "- Be Vietnam Pro: Copyright 2018 The Be Vietnam Pro Project Authors (https://github.com/bettergui/BeVietnamPro)",
    "- JetBrains Mono: Copyright 2020 The JetBrains Mono Project Authors (https://github.com/JetBrains/JetBrainsMono)",
)

_LICENSE_GROUP_ORDER = (
    ("mit", "MIT / MIT License"),
    ("mit-0", "MIT-0"),
    ("bsd", "BSD / BSD-3-Clause"),
    ("dual_apache_bsd", "Dual Permissive Apache-2.0 OR BSD"),
    ("psf", "Python Software Foundation License"),
    ("mpl", "Mozilla Public License 2.0 (file-level weak copyleft)"),
    ("other", "Other Declared Third-Party Licenses"),
)


def _strip_dep_name(spec: str) -> str:
    return re.split(r"[<>=!~\[; ]", spec.strip(), maxsplit=1)[0]


def _classify_license(license_text: str) -> str:
    low = license_text.strip().lower()
    if not low:
        raise ValueError("Component in SBOM/BOM has an empty license field")
    if low == "mit-0":
        return "mit-0"
    if low in {"mit", "mit license"}:
        return "mit"
    if "apache-2.0" in low and "bsd" in low:
        return "dual_apache_bsd"
    if "bsd" in low:
        return "bsd"
    if "psf" in low or "python software foundation" in low:
        return "psf"
    if "mpl" in low or "mozilla public license" in low:
        return "mpl"
    return "other"


def _load_components(sbom_path: Path) -> list[dict[str, str]]:
    if not sbom_path.is_file():
        raise FileNotFoundError(f"SBOM/BOM file not found: {sbom_path}")
    data = json.loads(sbom_path.read_text(encoding="utf-8"))
    raw_components = data.get("components")
    if not isinstance(raw_components, list) or not raw_components:
        raise ValueError(f"{sbom_path.name} contains no components")
    components: list[dict[str, str]] = []
    for item in raw_components:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        version = str(item.get("version") or "").strip()
        lic = str(item.get("license") or "").strip()
        if not lic and isinstance(item.get("licenses"), list):
            parts = []
            for entry in item["licenses"]:
                if isinstance(entry, dict):
                    lic_obj = entry.get("license")
                    if isinstance(lic_obj, dict):
                        parts.append(str(lic_obj.get("id") or lic_obj.get("name") or "").strip())
                    elif entry.get("expression"):
                        parts.append(str(entry["expression"]).strip())
            lic = " OR ".join(p for p in parts if p)
        if not name or not version or not lic:
            raise ValueError(f"Component missing name/version/license in {sbom_path.name}: {item!r}")
        components.append(
            {
                "name": name,
                "version": version,
                "license": lic,
                "marker": str(item.get("marker") or "").strip(),
                "home_page": str(item.get("home_page") or "").strip(),
            }
        )
    return sorted(components, key=lambda c: (c["name"].lower(), c["version"], c["marker"]))


def _load_pyproject_info(pyproject_path: Path) -> tuple[str, dict[str, list[str]]]:
    doc = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    project = doc.get("project") or {}
    lic = project.get("license")
    lic_text = str(lic.get("text") if isinstance(lic, dict) else lic or "").strip()
    if lic_text != "MIT":
        raise ValueError(f"pyproject.toml [project].license must be MIT, got {lic_text!r}")
    opt_deps = project.get("optional-dependencies") or {}
    extras: dict[str, list[str]] = {}
    for group, specs in sorted(opt_deps.items()):
        if isinstance(specs, list):
            extras[str(group)] = [_strip_dep_name(str(s)) for s in specs if _strip_dep_name(str(s))]
    return lic_text, extras


def _load_dsh_peers(package_json_path: Path) -> list[tuple[str, str]]:
    data: dict[str, Any] = json.loads(package_json_path.read_text(encoding="utf-8"))
    peers = data.get("peerDependencies") or {}
    if not isinstance(peers, dict):
        return []
    return [(str(name), str(ver)) for name, ver in sorted(peers.items())]


def _holder_line(license_path: Path) -> str:
    if not license_path.is_file():
        raise FileNotFoundError(f"Root LICENSE file not found: {license_path}")
    lines = license_path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].strip() != "MIT License":
        raise ValueError("Root LICENSE must declare 'MIT License' on line 1")
    for line in lines[1:6]:
        if line.strip().startswith("Copyright (c)"):
            return line.strip()
    raise ValueError("Root LICENSE is missing a Copyright (c) line")


def _count_frames(repo_root: Path) -> tuple[int, int]:
    domains_dir = repo_root / "exported_skills" / "domains"
    tasks_dir = repo_root / "exported_skills" / "tasks"
    domain_count = len(list(domains_dir.rglob("skill-contract.yml"))) if domains_dir.is_dir() else 0
    task_count = len(list(tasks_dir.rglob("skill-contract.yml"))) if tasks_dir.is_dir() else 0
    return domain_count, task_count


def render_notice(repo_root: Path = REPO_ROOT, sbom_path: Path | None = None) -> str:
    """Render the deterministic NOTICE file content from repository metadata and BOM.json."""
    resolved_sbom = sbom_path or (repo_root / "BOM.json")
    holder = _holder_line(repo_root / "LICENSE")
    _, extras = _load_pyproject_info(repo_root / "pyproject.toml")
    dsh_peers = _load_dsh_peers(repo_root / "integrations" / "dsh" / "package.json")
    components = _load_components(resolved_sbom)
    domain_count, task_count = _count_frames(repo_root)

    has_landing = (repo_root / "landing").is_dir()
    ofl_path = repo_root / "landing" / "assets" / "fonts" / "OFL-fonts.txt"
    if has_landing and not ofl_path.is_file():
        raise FileNotFoundError(f"Expected font license notice missing: {ofl_path}")

    grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
    for comp in components:
        grouped[_classify_license(comp["license"])].append(comp)

    lines: list[str] = [
        "Architect Agent Framework",
        holder,
        "",
        "This product is licensed under the MIT License (see LICENSE).",
        "",
        "1. Framework Code, Descriptors, Templates, and Plugin Surfaces (MIT)",
        "------------------------------------------------------------------",
        "The Architect Agent Framework runtime package (`architect_framework/`), contracts",
        "(`contracts/`), scripts (`scripts/`), plugin surfaces (`agents/`, `commands/`,",
        "`hooks/`, `.claude-plugin/`, `.codex-plugin/`, `.dsh/`), DSH Cordis integration",
        "(`integrations/dsh/`), and bundled skill frame descriptors, runtime skill, and",
        "shared assets under `exported_skills/` are released under the MIT License, except",
        "where a separate third-party license is explicitly noted below.",
        "",
        "2. Separation of Framework Code and External Skill Content (SPEC_12 S12.1 #15, #19; SPEC_20 S20.2)",
        "--------------------------------------------------------------------------------------------------",
        "The bundled `exported_skills/` directory ships descriptors (`skill-contract.yml`,",
        f"`workspace-template.yml` for {domain_count} domain frames and `skill-contract.yml` for {task_count} task",
        "frames) and shared templates, references, and validators (`exported_skills/_shared/`).",
        "No external third-party skill content (`SKILL.md` or `references/` from separate skill",
        "packs) is bundled in this repository.",
        "",
        "User-supplied skill roots configured via `AAF_SKILL_ROOTS` or `~/.aaf/config.json`",
        "(`skill_roots[]`) are governed by their own authors' or sellers' licenses. The runtime",
        "reads user skill roots in place, treats skill package text as untrusted input, records",
        "root paths/digests and leaf origins in `.aaf/derived/<digest>/manifest.json`, and",
        "never copies external skill packages into distribution artifacts. Bundled frame",
        "descriptors and shared assets under `exported_skills/` ship under the root MIT `LICENSE`",
        "(SPEC_12 S12.1 #15).",
        "",
        *((
            "3. Bundled Third-Party Font Software (SIL Open Font License 1.1 - NOT MIT)",
            "--------------------------------------------------------------------------",
            "The self-hosted WOFF2 font files under `landing/assets/fonts/` are licensed",
            "exclusively under the SIL Open Font License, Version 1.1:",
            "",
            *_FONT_LINES,
            "",
        ) if has_landing else ()),
        "3. Third-Party Runtime Python Dependencies (`requirements.lock.txt` / `BOM.json`)",
        "---------------------------------------------------------------------------------",
        "Architect Agent Framework depends on the following third-party Python packages pinned",
        "in `requirements.lock.txt` and recorded in `BOM.json` (verified against PyPI via",
        "`python scripts/pin_dependencies.py --check`; none of these packages are vendored in",
        "source form inside this repository):",
    ]

    for key, heading in _LICENSE_GROUP_ORDER:
        items = grouped.get(key)
        if not items:
            continue
        plural = "package" if len(items) == 1 else "packages"
        lines.append("")
        lines.append(f"{heading} ({len(items)} {plural}):")
        for comp in items:
            detail_parts = [comp["license"]]
            if comp["marker"]:
                detail_parts.append(f"environment marker: {comp['marker']}")
            suffix = f" - {comp['home_page']}" if comp["home_page"] else ""
            lines.append(f"- {comp['name']} {comp['version']} ({'; '.join(detail_parts)}){suffix}")
        if key == "mpl":
            lines.extend(
                [
                    "Note: MPL-2.0 packages are used unmodified as external dependencies. Under MPL-2.0",
                    "Section 3.3, an unmodified MPL-2.0 library may be combined with an MIT-licensed larger",
                    "work; source files belonging to those dependencies remain under MPL-2.0.",
                ]
            )

    lines.extend(
        [
            "",
            "4. Optional, Peer, and External Tooling Dependencies (Not Bundled)",
            "------------------------------------------------------------------",
        ]
    )
    for group_name, pkg_names in extras.items():
        extra_note = (
            " (includes `axe.min.js` 4.12.1 under MPL-2.0 for UI test execution only)"
            if group_name == "ui"
            else ""
        )
        lines.append(
            f"- Optional `{group_name}` extra (`pyproject.toml` `[project.optional-dependencies]`): "
            f"{', '.join(f'`{p}`' for p in pkg_names)}{extra_note}. Not bundled in the core wheel or plugin zip."
        )
    peer_str = ", ".join(f"`{name}` ({ver})" for name, ver in dsh_peers)
    lines.extend(
        [
            f"- DSH Cordis peer dependencies (`integrations/dsh/package.json` `peerDependencies`): "
            f"{peer_str}. Supplied by the host DSH installation at runtime; never vendored or redistributed in this repository.",
            "- External CLI tool (required for source-code indexing): CodeGraph v1.6.5 (https://github.com/colbymchenry/codegraph, MIT License). "
            "User-installed separately and invoked via `AAF_CODEGRAPH_BIN`, `codegraph_bin`, or `PATH`; never bundled.",
            "",
            "5. Open-Source Design Provenance (Conceptual Adaptation Only)",
            "------------------------------------------------------------",
            "Design concepts adapted in `exported_skills/` are documented in",
            "`exported_skills/_shared/references/open-source-provenance.md` (Agent Skills",
            "specification, Anthropic skills, OpenAI plugins, Microsoft Agent Framework,",
            "Inspect AI, Promptfoo, LangGraph, DeepEval). No third-party skill text or",
            "upstream code is copied into `exported_skills/`.",
        ]
    )

    return "\n".join(lines) + "\n"


def check_notice(repo_root: Path = REPO_ROOT, *, sbom_path: Path | None = None, output_path: Path | None = None) -> tuple[bool, str]:
    """Compare existing NOTICE on disk against the freshly rendered content."""
    target = output_path or (repo_root / "NOTICE")
    expected = render_notice(repo_root, sbom_path=sbom_path)
    if not target.is_file():
        return False, f"NOTICE=FAIL missing {target}"
    raw = target.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        return False, f"NOTICE=FAIL {target} contains a UTF-8 BOM"
    if b"\r\n" in raw:
        return False, f"NOTICE=FAIL {target} contains CRLF line endings"
    actual = raw.decode("utf-8")
    if actual == expected:
        return True, f"NOTICE=PASS path={target.name} lines={len(actual.splitlines())}"
    diff = "".join(
        difflib.unified_diff(
            actual.splitlines(keepends=True),
            expected.splitlines(keepends=True),
            fromfile=f"{target.name} (current)",
            tofile=f"{target.name} (expected)",
        )
    )
    return False, f"NOTICE=FAIL drift detected; run `python scripts/build_notice.py --write`\n{diff}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true", help="write root NOTICE with LF line endings")
    mode.add_argument("--check", action="store_true", help="verify root NOTICE matches BOM.json, pyproject.toml, and package.json")
    parser.add_argument("--sbom", type=Path, default=None, help="optional SBOM/BOM JSON path (default: BOM.json)")
    parser.add_argument("--output", type=Path, default=None, help="optional NOTICE output path (default: NOTICE)")
    args = parser.parse_args(argv)

    target = (args.output or (REPO_ROOT / "NOTICE")).resolve()
    sbom = args.sbom.resolve() if args.sbom else None

    try:
        if args.write:
            rendered = render_notice(REPO_ROOT, sbom_path=sbom)
            target.write_bytes(rendered.encode("utf-8"))
            print(f"NOTICE=WROTE path={target.name} lines={len(rendered.splitlines())}")
            return 0
        ok, message = check_notice(REPO_ROOT, sbom_path=sbom, output_path=target)
    except (OSError, ValueError, json.JSONDecodeError, tomllib.TOMLDecodeError) as exc:
        print(f"NOTICE=FAIL {exc}", file=sys.stderr)
        return 1

    print(message, file=sys.stdout if ok else sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
