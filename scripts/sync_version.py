#!/usr/bin/env python3
"""Propagate ``VERSION`` across every shipped manifest, package file, and landing artefact.

``VERSION`` is the single hand-edited version authority (SPEC_17 A-14). Running this script writes every
derived site from ``VERSION``, and ``--check`` fails non-zero when any tracked site drifts or is missing.

Usage::

    python scripts/sync_version.py            # update every version site from VERSION
    python scripts/sync_version.py --check    # verify every site matches VERSION without writing
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import sys
import tomllib
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
SEMVER_RE = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$"
)
SEMVER_TOKEN_RE = re.compile(
    r"\d+\.\d+\.\d+(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
)
REQUIRED_CONFIG_KEYS = (
    "productName",
    "upstreamRepository",
    "upstreamBranch",
    "upstreamVersionFile",
    "sourceRepositoryUrl",
    "pagesUrl",
)


def validate_version(version: str) -> str:
    """Validate that ``version`` is a strict SemVer string and strip outer whitespace."""
    value = version.strip()
    if not SEMVER_RE.fullmatch(value):
        raise ValueError(f"Upstream VERSION is not valid SemVer: {value!r}")
    return value


def read_version(root: Path = REPO_ROOT) -> str:
    """Read and validate ``<root>/VERSION``."""
    path = root / "VERSION"
    if not path.is_file():
        raise FileNotFoundError(f"Missing version authority: {path}")
    return validate_version(path.read_text(encoding="utf-8-sig"))


def load_config(config_path: Path) -> dict[str, Any]:
    """Load and validate ``landing/site.config.json``."""
    config = json.loads(config_path.read_text(encoding="utf-8"))
    if not isinstance(config, dict):
        raise ValueError("site.config.json must contain a JSON object")
    for key in REQUIRED_CONFIG_KEYS:
        val = config.get(key)
        if not isinstance(val, str) or not val.strip():
            raise ValueError(f"site.config.json: {key} must be a non-empty string")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", str(config["upstreamRepository"])):
        raise ValueError("upstreamRepository must use owner/repository format")
    return config


def upstream_version_url(config: dict[str, Any]) -> str:
    """Construct the raw upstream ``VERSION`` URL declared in ``site.config.json``."""
    version_file = str(config["upstreamVersionFile"]).lstrip("/")
    if ".." in Path(version_file).parts:
        raise ValueError("upstreamVersionFile cannot traverse parent directories")
    return f"https://raw.githubusercontent.com/{config['upstreamRepository']}/{config['upstreamBranch']}/{version_file}"


def _load_module(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load module from {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write_lf(path: Path, content: str) -> bool:
    normalized = content.replace("\r\n", "\n")
    if path.exists() and path.read_text(encoding="utf-8") == normalized:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(normalized, encoding="utf-8", newline="\n")
    return True


def _sync_pyproject(path: Path, version: str, check: bool) -> list[str]:
    if not path.is_file():
        return ["pyproject.toml is missing"]
    text = path.read_text(encoding="utf-8")
    current = str((tomllib.loads(text).get("project") or {}).get("version", ""))
    if check:
        return [] if current == version else [f"pyproject.toml: expected {version!r}, found {current!r}"]
    lines = text.splitlines(keepends=True)
    in_project = False
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            in_project = stripped == "[project]"
        elif in_project and re.match(r'^version\s*=\s*"[^"]*"', stripped):
            lines[index] = re.sub(r'^(version\s*=\s*)"[^"]*"', rf'\g<1>"{version}"', line, count=1)
            _write_lf(path, "".join(lines))
            return []
    raise ValueError("pyproject.toml is missing [project].version")


def _sync_json_version_field(path: Path, rel: str, version: str, check: bool) -> list[str]:
    if not path.is_file():
        return [f"{rel} is missing"]
    text = path.read_text(encoding="utf-8")
    doc = json.loads(text)
    current = str(doc.get("version", ""))
    if check:
        return [] if current == version else [f"{rel}: expected {version!r}, found {current!r}"]
    updated, count = re.subn(r'^(\s*"version"\s*:\s*)"[^"]*"', rf'\g<1>"{version}"', text, count=1, flags=re.M)
    if count != 1 or str(json.loads(updated).get("version", "")) != version:
        doc["version"] = version
        updated = json.dumps(doc, ensure_ascii=False, indent=2) + "\n"
    _write_lf(path, updated)
    return []


def _docstring_version(text: str) -> str:
    match = re.search(rf"\bv({SEMVER_TOKEN_RE.pattern})", "\n".join(text.splitlines()[:12]))
    return match.group(1) if match else ""


def _replace_docstring_version(text: str, version: str, rel: str) -> str:
    lines = text.splitlines(keepends=True)
    for index in range(min(len(lines), 12)):
        match = re.search(rf"(\bv)({SEMVER_TOKEN_RE.pattern})", lines[index])
        if match:
            lines[index] = lines[index][: match.start()] + f"v{version}" + lines[index][match.end() :]
            return "".join(lines)
    raise ValueError(f"{rel} docstring has no v<semver> marker")


def _sync_python_header(path: Path, rel: str, version: str, check: bool, *, var_name: str | None = None) -> list[str]:
    if not path.is_file():
        return [f"{rel} is missing"]
    text = path.read_text(encoding="utf-8")
    if check:
        problems: list[str] = []
        if var_name != "ENGINE_VERSION":
            found_doc = _docstring_version(text)
            if found_doc != version:
                problems.append(f"{rel} docstring: expected {version!r}, found {found_doc!r}")
        if var_name:
            match = re.search(rf'^{re.escape(var_name)}\s*=\s*"([^"]*)"', text, re.M)
            found_var = match.group(1) if match else ""
            if found_var != version:
                problems.append(f"{rel} {var_name}: expected {version!r}, found {found_var!r}")
        return problems
    updated = _replace_docstring_version(text, version, rel) if var_name != "ENGINE_VERSION" else text
    if var_name:
        updated, count = re.subn(rf'^({re.escape(var_name)}\s*=\s*)"[^"]*"', rf'\g<1>"{version}"', updated, count=1, flags=re.M)
        if count != 1:
            raise ValueError(f"{rel} is missing {var_name} assignment")
    _write_lf(path, updated)
    return []


def _sync_heading_doc(path: Path, rel: str, version: str, check: bool, *, require_semver_line: bool) -> list[str]:
    if not path.is_file():
        return [f"{rel} is missing"]
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    for index, line in enumerate(lines):
        if not line.startswith("#"):
            continue
        match = SEMVER_TOKEN_RE.search(line)
        if require_semver_line and match is None:
            continue
        found = match.group(0) if match else ""
        if check:
            return [] if found == version else [f"{rel} heading: expected {version!r}, found {found!r}"]
        if match is not None:
            lines[index] = line[: match.start()] + version + line[match.end() :]
            _write_lf(path, "".join(lines))
        return []
    return [f"{rel} heading: expected {version!r}, found '<absent>'"]


def write_landing_version_json(landing_root: Path, version: str, update_lock: bool = False) -> tuple[bool, bool]:
    """Write ``landing/version.json`` from ``site.config.json`` and optionally ``UPSTREAM_VERSION``."""
    version_json_path = landing_root / "version.json"
    config_path = landing_root / "site.config.json"
    lock_changed = _write_lf(landing_root / "UPSTREAM_VERSION", f"{version}\n") if update_lock else False
    if not config_path.is_file():
        if not version_json_path.is_file():
            return False, lock_changed
        data = json.loads(version_json_path.read_text(encoding="utf-8"))
        data["version"] = version
        return _write_lf(version_json_path, json.dumps(data, ensure_ascii=False, indent=2) + "\n"), lock_changed
    config = load_config(config_path)
    source_url = upstream_version_url(config)
    built_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    if not update_lock and version_json_path.is_file():
        existing = json.loads(version_json_path.read_text(encoding="utf-8"))
        if isinstance(existing, dict) and existing.get("version") == version and existing.get("source") == source_url and existing.get("builtAt"):
            built_at = str(existing["builtAt"])
    payload = {
        "version": version, "displayName": config["productName"], "repository": config["sourceRepositoryUrl"],
        "upstreamRepository": config["upstreamRepository"], "upstreamBranch": config["upstreamBranch"],
        "sourceVersionFile": config["upstreamVersionFile"], "source": source_url, "builtAt": built_at,
    }
    return _write_lf(version_json_path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n"), lock_changed


def _sync_landing_site_data(root: Path, version: str, check: bool, *, landing_root: Path | None = None) -> list[str]:
    landing_dir = landing_root if landing_root is not None else (root / "landing")
    rel, path = "landing/site-data.json", landing_dir / "site-data.json"
    if not path.is_file():
        return [f"{rel} is missing"]
    builder_path = REPO_ROOT / "scripts" / "build_landing_data.py"
    builder = _load_module("sync_build_landing_data", builder_path) if builder_path.is_file() else None
    if builder is not None and root == REPO_ROOT and landing_root is None and (root / "contracts" / "harnesses").is_dir() and (root / "install.py").is_file():
        stale = builder.build(check=check)
        return [f"{rel}: {item}" for item in stale] if check else []
    doc = json.loads(path.read_text(encoding="utf-8"))
    binding = doc.get("binding") if isinstance(doc.get("binding"), dict) else {}
    if check:
        problems: list[str] = []
        if str(doc.get("version", "")) != version:
            problems.append(f"{rel} version: expected {version!r}, found {doc.get('version')!r}")
        if str(binding.get("product_version", "")) != version:
            problems.append(f"{rel} binding.product_version: expected {version!r}, found {binding.get('product_version')!r}")
        if builder is not None and "digest" in binding and str(binding.get("digest")) != builder.digest(doc):
            problems.append(f"{rel} binding.digest is stale")
        return problems
    doc["version"] = version
    if isinstance(doc.get("binding"), dict):
        doc["binding"]["product_version"] = version
        if builder is not None and "digest" in doc["binding"]:
            doc["binding"]["digest"] = builder.digest(doc)
    _write_lf(path, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
    return []


def _extract_software_version(graph: Any) -> str:
    for node in (graph if isinstance(graph, list) else []):
        if isinstance(node, dict) and node.get("@type") == "SoftwareApplication":
            return str(node.get("softwareVersion", ""))
    return ""


def _span_version(html: str, span_id: str, new_version: str | None = None) -> tuple[str, str]:
    pattern = rf'(<span\b[^>]*\bid="{re.escape(span_id)}"[^>]*>)([^<]*)(</span>)'
    if new_version is not None:
        updated, count = re.subn(pattern, rf"\g<1>v{new_version}\g<3>", html, count=1)
        if count != 1:
            raise ValueError(f"landing/index.html is missing #{span_id}")
        return updated, new_version
    match = re.search(pattern, html)
    return html, (match.group(2).strip().lstrip("v") if match else "")


def _sync_landing_metadata_and_html(root: Path, version: str, check: bool, *, landing_root: Path | None = None) -> list[str]:
    landing = landing_root if landing_root is not None else (root / "landing")
    meta_path, html_path = landing / "metadata.json", landing / "index.html"
    problems: list[str] = []
    meta_script = landing / "scripts" / "build_metadata.py"
    full_meta = meta_script.is_file() and all((landing / name).is_file() for name in ("site.config.json", "CLAIMS.csv", "script.js"))
    if full_meta:
        meta_mod = _load_module("sync_build_metadata", meta_script)
        if not check:
            config = meta_mod.read_config()
            metadata = meta_mod.render(config)
            _write_lf(meta_path, meta_mod.render_metadata_text(config))
            _write_lf(landing / "sitemap.xml", meta_mod.render_sitemap_text(config))
            _write_lf(landing / "robots.txt", meta_mod.render_robots_text(config))
            if not html_path.is_file():
                raise FileNotFoundError("landing/index.html is missing")
            block_re = re.compile(rf"[ \t]*{re.escape(meta_mod.BLOCK_BEGIN)}.*?{re.escape(meta_mod.BLOCK_END)}\n?", re.S)
            html, count = block_re.subn(meta_mod.render_head_block(metadata), html_path.read_text(encoding="utf-8"), count=1)
            if count != 1:
                raise ValueError("landing/index.html is missing generated metadata block")
            html, _ = _span_version(html, "version", version)
            html, _ = _span_version(html, "footer-version", version)
            _write_lf(html_path, html)
            return []
        problems.extend(f"landing metadata check: {item}" for item in meta_mod.check())
    if not meta_path.is_file():
        problems.append("landing/metadata.json is missing")
    else:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        sw_ver = _extract_software_version((meta.get("structured_data") or {}).get("@graph"))
        if check:
            if str(meta.get("version", "")) != version:
                problems.append(f"landing/metadata.json version: expected {version!r}, found {meta.get('version')!r}")
            if sw_ver != version:
                problems.append(f"landing/metadata.json softwareVersion: expected {version!r}, found {sw_ver!r}")
        else:
            meta["version"] = version
            for node in (meta.get("structured_data") or {}).get("@graph") or []:
                if isinstance(node, dict) and node.get("@type") == "SoftwareApplication":
                    node["softwareVersion"] = version
            _write_lf(meta_path, json.dumps(meta, ensure_ascii=False, indent=2) + "\n")
    if not html_path.is_file():
        return problems + ["landing/index.html is missing"]
    html = html_path.read_text(encoding="utf-8")
    if not check:
        html, count = re.subn(r'("softwareVersion"\s*:\s*)"[^"]*"', rf'\g<1>"{version}"', html, count=1)
        if count != 1:
            raise ValueError("landing/index.html is missing softwareVersion")
        html, _ = _span_version(html, "version", version)
        html, _ = _span_version(html, "footer-version", version)
        _write_lf(html_path, html)
        return problems
    ld_match = re.search(r'<script type="application/ld\+json">\s*(\{.*?\})\s*</script>', html, re.S)
    ld_ver = _extract_software_version(json.loads(ld_match.group(1)).get("@graph")) if ld_match else ""
    if ld_ver != version:
        problems.append(f"landing/index.html softwareVersion: expected {version!r}, found {ld_ver!r}")
    for span_id in ("version", "footer-version"):
        if _span_version(html, span_id)[1] != version:
            problems.append(f"landing/index.html #{span_id}: expected {version!r}, found {_span_version(html, span_id)[1]!r}")
    return problems


def _sync_landing_og(root: Path, version: str, check: bool, skip_og: bool, *, landing_root: Path | None = None) -> list[str]:
    landing = landing_root if landing_root is not None else (root / "landing")
    png_path, sidecar_path = landing / "assets" / "og.png", landing / "assets" / "og.json"
    if check:
        problems: list[str] = [] if png_path.is_file() else ["landing/assets/og.png is missing"]
        if not sidecar_path.is_file():
            return problems + ["landing/assets/og.json is missing"]
        sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
        if str(sidecar.get("rendered_version", "")) != version:
            problems.append(f"landing/assets/og.json rendered_version: expected {version!r}, found {sidecar.get('rendered_version')!r}")
        if png_path.is_file() and str(sidecar.get("sha256", "")) != hashlib.sha256(png_path.read_bytes()).hexdigest():
            problems.append("landing/assets/og.json sha256 does not match landing/assets/og.png")
        return problems
    png_digest = hashlib.sha256(png_path.read_bytes()).hexdigest() if png_path.is_file() else ""
    current = json.loads(sidecar_path.read_text(encoding="utf-8")) if sidecar_path.is_file() else {}
    if png_path.is_file() and sidecar_path.is_file() and current.get("rendered_version") == version and current.get("sha256") == png_digest:
        return []
    og_builder = landing / "scripts" / "build_og_image.py"
    if not skip_og and og_builder.is_file() and (landing / "og-template.html").is_file():
        _load_module("sync_build_og_image", og_builder).write(version)
        return []
    if sidecar_path.is_file():
        current["rendered_version"] = version
        if png_digest:
            current["sha256"] = png_digest
        _write_lf(sidecar_path, json.dumps(current, ensure_ascii=False, indent=2) + "\n")
    return []


def _sync_marketplace_manifest(path: Path, version: str, check: bool, *, require_present: bool) -> list[str]:
    if not path.is_file():
        return [".claude-plugin/marketplace.json is missing"] if require_present else []
    doc = json.loads(path.read_text(encoding="utf-8"))
    meta = doc.get("metadata") if isinstance(doc.get("metadata"), dict) else {}
    plugins = doc.get("plugins") if isinstance(doc.get("plugins"), list) else []
    if check:
        problems: list[str] = []
        if str(meta.get("version", "")) != version:
            problems.append(f".claude-plugin/marketplace.json metadata.version: expected {version!r}, found {meta.get('version')!r}")
        for idx, plugin in enumerate(plugins):
            if isinstance(plugin, dict) and str(plugin.get("version", "")) != version:
                problems.append(f".claude-plugin/marketplace.json plugins[{idx}].version: expected {version!r}, found {plugin.get('version')!r}")
        return problems
    if isinstance(doc.get("metadata"), dict):
        doc["metadata"]["version"] = version
    for plugin in plugins:
        if isinstance(plugin, dict):
            plugin["version"] = version
    _write_lf(path, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
    return []


def run_sync_or_check(root: Path = REPO_ROOT, check: bool = False, skip_og: bool = False, *, landing_root: Path | None = None) -> list[str]:
    """Synchronize or verify every version site under ``root`` against ``<root>/VERSION``."""
    version = read_version(root)
    problems: list[str] = []
    problems.extend(_sync_pyproject(root / "pyproject.toml", version, check))
    problems.extend(_sync_json_version_field(root / ".claude-plugin" / "plugin.json", ".claude-plugin/plugin.json", version, check))
    problems.extend(_sync_json_version_field(root / ".codex-plugin" / "plugin.json", ".codex-plugin/plugin.json", version, check))
    problems.extend(_sync_marketplace_manifest(root / ".claude-plugin" / "marketplace.json", version, check, require_present=root == REPO_ROOT))
    problems.extend(_sync_python_header(root / "architect_framework" / "__init__.py", "architect_framework/__init__.py", version, check, var_name="__version__"))
    problems.extend(_sync_python_header(root / "scripts" / "architect_runtime.py", "scripts/architect_runtime.py", version, check))
    problems.extend(_sync_python_header(root / "architect_framework" / "interfaces" / "cli" / "main.py", "architect_framework/interfaces/cli/main.py", version, check))
    problems.extend(_sync_python_header(root / "install.py", "install.py", version, check, var_name="ENGINE_VERSION"))
    problems.extend(_sync_json_version_field(root / "integrations" / "dsh" / "package.json", "integrations/dsh/package.json", version, check))
    landing_dir = landing_root.resolve() if landing_root is not None else ((root / "landing") if (root / "landing").is_dir() else None)
    if landing_dir is not None and landing_dir.is_dir():
        if check:
            vjson = landing_dir / "version.json"
            if vjson.is_file() and str(json.loads(vjson.read_text(encoding="utf-8")).get("version", "")) != version:
                problems.append(f"landing/version.json: expected {version!r}")
        else:
            write_landing_version_json(landing_dir, version, update_lock=False)
        problems.extend(_sync_landing_site_data(root, version, check, landing_root=landing_dir))
        problems.extend(_sync_landing_metadata_and_html(root, version, check, landing_root=landing_dir))
        problems.extend(_sync_landing_og(root, version, check, skip_og, landing_root=landing_dir))
    problems.extend(_sync_heading_doc(root / "README.md", "README.md", version, check, require_semver_line=True))
    if (root / "CHANGELOG.md").is_file():
        problems.extend(_sync_heading_doc(root / "CHANGELOG.md", "CHANGELOG.md", version, check, require_semver_line=False))
    return problems


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for ``scripts/sync_version.py``."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=REPO_ROOT, help="Repository root containing VERSION")
    parser.add_argument("--landing-root", type=Path, default=None, help="Optional standalone landing repository checkout")
    parser.add_argument("--check", action="store_true", help="Exit 1 when any version site disagrees with VERSION")
    parser.add_argument("--skip-og", action="store_true", help="Do not invoke Chromium to re-render og.png")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    try:
        version = read_version(root)
        problems = run_sync_or_check(root=root, check=args.check, skip_og=args.skip_og, landing_root=args.landing_root)
    except (OSError, ValueError, KeyError, json.JSONDecodeError, tomllib.TOMLDecodeError, RuntimeError) as exc:
        print(f"SYNC_VERSION=FAIL {exc}", file=sys.stderr)
        return 1
    if problems:
        for problem in problems:
            print(f"  FAIL {problem}")
        print(f"SYNC_VERSION=FAIL version={version} issues={len(problems)}")
        return 1
    mode = "CHECK_PASS" if args.check else "SYNCED"
    print(f"SYNC_VERSION={mode} version={version}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
