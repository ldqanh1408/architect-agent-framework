"""Generate and check `.claude-plugin/plugin.json` `agents` list from `agents/*.md` (SPEC_17 A-06, S17.4, S17.5).

Usage:
    python scripts/generate_plugin_agents.py [--root <repo_root>] [--check]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from architect_framework.domain.errors import SchemaError  # noqa: E402
from architect_framework.domain.models.agent_roles import load_agents_from_dir  # noqa: E402

GENERATED_BY = "scripts/generate_plugin_agents.py from agents/*.md — do not edit"


def discover_plugin_agents(repo_root: Path) -> list[str]:
    """Validate `agents/*.md` front matter and return the sorted `plugin.json` `agents` list."""
    agents = load_agents_from_dir(repo_root / "agents")
    return sorted(f"./agents/{name}.md" for name in agents)


def sync_plugin_agents(repo_root: Path, *, check: bool = False) -> tuple[bool, list[str], list[str]]:
    """Sync or check `.claude-plugin/plugin.json` `agents` against `agents/*.md`."""
    plugin_path = repo_root / ".claude-plugin" / "plugin.json"
    if not plugin_path.is_file():
        raise FileNotFoundError(f"Plugin manifest not found: {plugin_path}")

    with plugin_path.open(encoding="utf-8", newline="") as handle:
        raw_text = handle.read()
    newline = "\r\n" if "\r\n" in raw_text else "\n"
    manifest = json.loads(raw_text)
    current = list(manifest.get("agents") or [])
    expected = discover_plugin_agents(repo_root)

    if current == expected and manifest.get("_generated_by") == GENERATED_BY:
        return True, current, expected
    if check:
        return False, current, expected

    manifest["agents"] = expected
    manifest["_generated_by"] = GENERATED_BY
    rendered = json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"
    if newline == "\r\n":
        rendered = rendered.replace("\n", "\r\n")
    with plugin_path.open("w", encoding="utf-8", newline="") as handle:
        handle.write(rendered)
    return True, expected, expected


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate or check `.claude-plugin/plugin.json` `agents` from `agents/*.md`."
    )
    parser.add_argument("--root", type=Path, default=REPO_ROOT, help="Repository root directory")
    parser.add_argument("--check", action="store_true", help="Exit non-zero if plugin.json agents differs from agents/*.md")
    args = parser.parse_args(argv)

    repo_root = args.root.resolve()
    try:
        ok, current, expected = sync_plugin_agents(repo_root, check=args.check)
    except (OSError, ValueError, SchemaError) as exc:
        sys.stderr.write(f"ERROR: {exc}\n")
        return 1

    if not ok:
        sys.stderr.write(
            "ERROR: .claude-plugin/plugin.json `agents` is out of sync with agents/*.md\n"
            f"  current:  {current}\n"
            f"  expected: {expected}\n"
            "Run: python scripts/generate_plugin_agents.py\n"
        )
        return 1

    action = "OK" if args.check else "UPDATED"
    sys.stdout.write(f"{action}: .claude-plugin/plugin.json agents ({len(expected)} entries)\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
