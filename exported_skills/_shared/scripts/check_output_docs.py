#!/usr/bin/env python3
"""Verify generated output documents against SDD workspace rules, skill-contract.yml, and B-Templates."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
import yaml

for candidate in Path(__file__).resolve().parents:
    if (candidate / "architect_framework/__init__.py").is_file():
        sys.path.insert(0, str(candidate))
        break

_MUSTACHE_RE = re.compile(r"\{\{([A-Z0-9_]+)\}\}")


def _verify_contract_and_templates(
    workspace: Path,
    contract_path: Path | None,
    owns_root: str | None,
    template_root: Path | None,
) -> list[dict[str, str]]:
    findings: list[dict[str, str]] = []
    sc = {}
    if contract_path and contract_path.is_file():
        sc = yaml.safe_load(contract_path.read_text(encoding="utf-8")) or {}
    fit_pfx = str(sc.get("fitness_prefix") or "")
    search_dir = workspace / owns_root.strip("/") if owns_root else workspace / "architecture"
    if not search_dir.exists():
        return findings

    for md_file in sorted(search_dir.rglob("*.md")):
        txt = md_file.read_text(encoding="utf-8", errors="ignore")
        rel = md_file.relative_to(workspace).as_posix()
        leftover = sorted(set(_MUSTACHE_RE.findall(txt)))
        if leftover:
            findings.append({
                "code": "ERR-CONTRACT-UNREPLACED-MUSTACHE",
                "path": rel,
                "message": f"Unreplaced mustache placeholders: {leftover}",
            })
        if fit_pfx and md_file.name == "fitness-self-check.md" and fit_pfx not in txt:
            findings.append({
                "code": "ERR-CONTRACT-FITNESS-PREFIX",
                "path": rel,
                "message": f"Missing required fitness_prefix {fit_pfx!r} in {rel}",
            })
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace")
    parser.add_argument("--contract", type=Path, default=None)
    parser.add_argument("--owns-root", type=str, default=None)
    parser.add_argument("--template-root", type=Path, default=None)
    args = parser.parse_args(argv)

    ws = Path(args.workspace).resolve()
    contract_findings = _verify_contract_and_templates(ws, args.contract, args.owns_root, args.template_root)

    if (ws / "sdd-workspace.yml").is_file():
        try:
            from architect_framework.sdd_bridge import check
            report = check(str(ws))
            if contract_findings:
                report.setdefault("findings", []).extend(contract_findings)
                report["exit_code"] = 1
                report["status"] = "FAIL"
            print(json.dumps(report, ensure_ascii=False))
            return int(report.get("exit_code", 0))
        except ImportError:
            pass

    status = "FAIL" if contract_findings else "PASS"
    code = 1 if contract_findings else 0
    print(json.dumps({"status": status, "findings": contract_findings, "exit_code": code}, ensure_ascii=False))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
