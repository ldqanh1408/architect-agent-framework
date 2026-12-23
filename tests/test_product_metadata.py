"""Product metadata must describe the product as it is today (task M0-11, finding PD-11)."""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STALE = ("free catalog", "paid agent", "master plan v32", "free skills", "paid skills")


def _descriptions() -> dict[str, str]:
    found: dict[str, str] = {}
    for rel in (".claude-plugin/plugin.json", ".codex-plugin/plugin.json"):
        data = json.loads((ROOT / rel).read_text(encoding="utf-8"))
        found[f"{rel}:description"] = data["description"]
        long_text = (data.get("interface") or {}).get("longDescription")
        if long_text:
            found[f"{rel}:longDescription"] = long_text
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    found["pyproject.toml:description"] = pyproject["project"]["description"]
    return found


def test_no_description_names_an_edition_or_a_retired_plan() -> None:
    for where, text in _descriptions().items():
        lowered = text.lower()
        assert not [word for word in STALE if word in lowered], f"{where} still carries stale wording: {text!r}"


def test_descriptions_agree_across_manifests() -> None:
    values = {where: text for where, text in _descriptions().items() if where.endswith(":description")}
    assert len(set(values.values())) == 1, f"short descriptions differ: {values}"


def test_description_states_what_the_product_does() -> None:
    text = _descriptions()[".claude-plugin/plugin.json:description"].lower()
    for needle in ("architecture", "document", "mcp"):  # the Console left the description with P02-09
        assert needle in text, f"description does not mention {needle!r}"


def test_mcp_tool_count_in_description_matches_the_server() -> None:
    source = "\n".join(
        path.read_text(encoding="utf-8") for path in (ROOT / "architect_framework" / "interfaces" / "mcp").glob("*.py")
    )
    tools = set(re.findall(r"^    def (architect_[a-z_]+)\(", source, flags=re.MULTILINE))
    assert tools, "no MCP tool methods found in the server"
    text = _descriptions()[".claude-plugin/plugin.json:description"]
    counts = [int(n) for n in re.findall(r"(\d+)\s+(?:MCP\s+)?tools", text)]
    assert counts, "description must state the number of MCP tools"
    assert all(n == len(tools) for n in counts), f"description says {counts}, server exposes {len(tools)}"
