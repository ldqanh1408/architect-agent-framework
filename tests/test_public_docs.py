"""Checks for the public documentation and the HealthGrid example."""

from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "healthgrid_portfolio"


def public_guides() -> list[Path]:
    return [
        *sorted((ROOT / "docs").rglob("*.md")),
        *sorted(ROOT.glob("README*.md")),
        ROOT / "ONBOARDING.md",
        ROOT / "SUPPORT.md",
        *sorted((ROOT / "examples").rglob("*.md")),
        *sorted((ROOT / "commands").rglob("*.md")),
    ]


def test_public_guides_have_no_broken_relative_links() -> None:
    missing = []
    for guide in public_guides():
        for link in re.findall(r"\]\(([^\s)]+)\)", guide.read_text(encoding="utf-8-sig")):
            if link.startswith(("#", "https:", "http:", "mailto:")):
                continue
            target = unquote(link.split("#", 1)[0])
            if target and not (guide.parent / target).exists():
                missing.append((str(guide.relative_to(ROOT)), link))
    assert not missing


def test_public_guides_avoid_prohibited_terminology() -> None:
    assert not [
        str(guide.relative_to(ROOT))
        for guide in public_guides()
        if re.search("legacy", guide.read_text(encoding="utf-8-sig"), re.IGNORECASE)
    ]


def test_healthgrid_snapshot_and_video_are_linked() -> None:
    plan = json.loads((EXAMPLE / "stage2-tree-plan.json").read_text(encoding="utf-8-sig"))
    assert plan["node_count"] == len(plan["nodes"])
    assert plan["approved"] is True
    assert plan["stage3_pages_written"] == 0
    video = EXAMPLE / "healthgrid_aaf_launch_16x9.mp4"
    assert video.stat().st_size > 1024
    assert video.name in (EXAMPLE / "README.md").read_text(encoding="utf-8-sig")
    for readme in ROOT.glob("README*.md"):
        assert "examples/healthgrid_portfolio/" + video.name in readme.read_text(encoding="utf-8-sig")
