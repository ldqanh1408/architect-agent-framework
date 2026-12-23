#!/usr/bin/env python3
"""Enforce layer import boundaries against the real package graph (SPEC_15 S15.2, SPEC_17 S17.2 A-23).

The boundary rules are constants of this fitness script (D-29). This script
parses every module of the ``architect_framework`` package with ``ast`` and reports
a rule violation when a module imports a module a rule forbids. It also checks
that declared packages exist, every real package directory is declared, and every
``known_violations`` entry still observes an actual violation (a stale exception
fails the check).

Exit codes:
    0  the package graph satisfies the import boundary rules
    1  at least one violation, or the rule table is stale/invalid
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from collections import deque
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = "architect_framework"
CONTRACT_SOURCE = "scripts/check_import_contracts.py"
PRIVATE_CROSS_PACKAGE_RULE = "private_cross_package_imports"
PRIVATE_CROSS_PACKAGE_IMPORTS = "forbidden"
STDLIB_PLUS_JSONSCHEMA = frozenset(sys.stdlib_module_names) | {"jsonschema"}
CONSOLE_FILE_RE = re.compile(
    r"^architect_framework/(?:console/|application/console_[^/]*\.py$|interfaces/console_composition\.py$)"
)
AAF_SUBPATH_RE = re.compile(r"\.aaf[/\\]")
TAXONOMY_MARKERS = frozenset({"web_saas_and_b2b_platform", "fintech_payment_and_ledger", "data_architecture"})
WORD_LIST_TARGETS = frozenset({"_AFFIRMATIVE", "AFFIRMATIVE_WORDS"})
CLAUDE_NATIVE_FIELDS = frozenset({
    "hook_event_name", "hookSpecificOutput", "permissionDecision", "permissionDecisionReason",
    "additionalContext", "transcript_path", "agent_transcript_path", "stop_hook_active",
    "permission_mode", "tool_response", "tool_use_id", "scratchpad_dir", "prompt_id", "tool_input",
})
CORDIS_NATIVE_FIELDS = frozenset({
    "callId", "sessionId", "parentAgentId", "delegationDepth", "hostVersion", "jobId",
    "tools/pre-execute", "tools/execute", "tools/post-execute", "tools/result",
    "system-prompt/assemble", "agent/pre-step", "agent/created", "agent/disposed",
    "agent/turn-stopping", "session/created", "session/disposed", "session/event",
    "compaction/summary-error", "approval/request", "approval/decided",
    "ToolRuntime", "SystemPrompt", "parentAgent",
})
DESCRIPTOR_TOOL_NAME_MODS = frozenset({
    "architect_framework.application.dispatch_strategy",
    "architect_framework.application.observability_store",
    "architect_framework.application.orchestrator",
    "architect_framework.application.stages.stage4_receipt_jobs",
    "architect_framework.infrastructure.harnesses.registry",
    "architect_framework.infrastructure.harnesses.capability_sheet",
    "architect_framework.interfaces.mcp.tools_observe",
})
ENTRY_POINTS: tuple[str, ...] = (
    "architect_framework.launcher", "architect_framework.interfaces.bootstrap",
    "architect_framework.interfaces.cli.main", "architect_framework.interfaces.mcp.server", "architect_framework.interfaces.hooks",
)
EXTRA_FITNESS_RULES: tuple[str, ...] = ("native-payload-adapter-only", "layout-authority", "no-taxonomy-in-code", "no-word-lists", "no-unreachable-module")
DECLARED_PACKAGES: tuple[str, ...] = ("root", "domain", "application", "infrastructure", "interfaces", "console")
OPTIONAL_PACKAGES: frozenset[str] = frozenset({"console"})
RULES: tuple[dict[str, Any], ...] = (
    {"id": "domain-pure", "sources": ["architect_framework.domain"], "forbidden": ["architect_framework.application", "architect_framework.infrastructure", "architect_framework.interfaces", "architect_framework.console", "architect_framework.launcher", "yaml", "httpx", "markdown_it", "ast_grep_py"]},
    {"id": "application-inward", "sources": ["architect_framework.application"], "forbidden": ["architect_framework.infrastructure", "architect_framework.interfaces", "architect_framework.console", "architect_framework.launcher"]},
    {"id": "application-contract-gateway", "sources": ["architect_framework.application"], "forbidden": ["architect_framework.infrastructure.contracts.repository"]},
    {"id": "infrastructure-no-interfaces", "sources": ["architect_framework.infrastructure"], "forbidden": ["architect_framework.interfaces", "architect_framework.console", "architect_framework.launcher"]},
    {"id": "console-domain-ports-only", "sources": ["architect_framework.console"], "forbidden": ["architect_framework.application", "architect_framework.infrastructure", "architect_framework.interfaces", "architect_framework.launcher"]},
    {"id": "read-models-inward", "sources": ["architect_framework.application.read_models"], "forbidden": ["architect_framework.interfaces", "architect_framework.console", "architect_framework.infrastructure", "architect_framework.launcher"]},
    {"id": "composition-root-singleton", "sources": ["architect_framework.domain", "architect_framework.application", "architect_framework.infrastructure", "architect_framework.console"], "forbidden": ["architect_framework.interfaces"]},
    {"id": "no-host-sdk-in-core", "sources": ["architect_framework.domain", "architect_framework.application", "architect_framework.infrastructure", "architect_framework.console", "architect_framework.interfaces"], "forbidden": ["anthropic", "openai", "claude_agent_sdk", "openai_agents"]},
    {"id": "no-console-import", "sources": ["architect_framework.domain", "architect_framework.application", "architect_framework.infrastructure", "architect_framework.interfaces", "architect_framework.launcher"], "forbidden": ["architect_framework.console"]},
    {"id": "application-no-yaml", "sources": ["architect_framework.application"], "forbidden": ["yaml"]},
)
_KNOWN_ROWS: tuple[tuple[str, str, str, str], ...] = ()
KNOWN_VIOLATIONS: tuple[dict[str, str], ...] = tuple(
    {"rule": r, "source": s, "import": i, "reason": why} for r, s, i, why in _KNOWN_ROWS
)
DEFAULT_CONTRACT: dict[str, Any] = {
    "rules": list(RULES),
    "packages": list(DECLARED_PACKAGES),
    "private_cross_package_imports": PRIVATE_CROSS_PACKAGE_IMPORTS,
    "known_violations": list(KNOWN_VIOLATIONS),
}


class Violation(dict):
    """A single import-boundary violation (also the JSON record shape)."""


def module_of(path: Path, root: Path) -> tuple[str, bool]:
    """Return (absolute module name, is_package_init) for a Python file."""
    rel = path.relative_to(root).with_suffix("").as_posix()
    module = rel.replace("/", ".")
    if module.endswith(".__init__"):
        return module[: -len(".__init__")], True
    return module, False


def _resolve_from(module: str, is_init: bool, level: int, target: str | None) -> str:
    package = module if is_init else module.rsplit(".", 1)[0]
    parts = package.split(".")
    if level:
        keep = len(parts) - (level - 1)
        base = parts[:keep] if keep > 0 else []
        if target:
            base = base + target.split(".")
        return ".".join(base)
    return target or ""


def imported_modules(tree: ast.AST, module: str, is_init: bool) -> set[str]:
    """Resolve absolute and relative imports of one module to absolute module names."""
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = _resolve_from(module, is_init, node.level, node.module)
            if base or node.level:
                imported.add(base)
    return imported


def private_names(tree: ast.AST, module: str, is_init: bool) -> Iterable[tuple[str, str]]:
    """Yield (absolute module, private_name) for every from-import of a private name."""
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            base = _resolve_from(module, is_init, node.level, node.module)
            for alias in node.names:
                if alias.name.startswith("_") and not alias.name.startswith("__"):
                    yield (base, alias.name)


def matches(module: str, prefix: str) -> bool:
    return module == prefix or module.startswith(prefix + ".")


def package_of(module: str) -> str:
    parts = module.split(".")
    if len(parts) >= 2:
        return ".".join(parts[:2])
    return module


def actual_packages(root: Path) -> set[str]:
    """Top-level packages of the distribution: direct children that ship Python code.

    Nested packages (application/fsm, domain/ports, ...) belong to their declared
    parent package and are described by the parent's purpose, not declared again.
    """
    base = root / PACKAGE_ROOT
    packages: set[str] = set()
    for child in base.iterdir():
        if not child.is_dir() or child.name == "__pycache__":
            continue
        if any(
            path.suffix == ".py" and "__pycache__" not in path.parts
            for path in child.rglob("*.py")
        ):
            packages.add(child.name)
    return packages


def iter_modules(root: Path) -> Iterable[tuple[Path, str, str, str, bool]]:
    """Yield (path, relative_path, module, top_level_package, is_init)."""
    base = root / PACKAGE_ROOT
    for path in sorted(base.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        module, is_init = module_of(path, root)
        rel = path.relative_to(root).as_posix()
        yield path, rel, module, package_of(module), is_init


def _docstring_ids(tree: ast.AST) -> set[int]:
    return {
        id(n.body[0].value) for n in ast.walk(tree)
        if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
        and n.body and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)
    }


def _console_from_imports(tree: ast.AST, module: str, is_init: bool) -> set[str]:
    hits: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.ImportFrom):
            continue
        base = _resolve_from(module, is_init, node.level, node.module)
        for alias in node.names:
            if (base == "architect_framework.application" and alias.name.startswith("console_")) or (
                base == "architect_framework.interfaces" and alias.name == "console_composition"
            ):
                hits.add(f"{base}.{alias.name}")
    return hits


def _yaml_calls_in_ast(tree: ast.AST) -> bool:
    return any(
        isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "yaml"
        and n.attr in ("safe_load", "safe_load_all", "load", "compose")
        for n in ast.walk(tree)
    )


def _native_payload_hits(tree: ast.AST, docs: set[int], rel: str, module: str, imports: set[str]) -> list[str]:
    if rel == "architect_framework/interfaces/hook_protocol.py":
        return []
    hits = {"cordis"} if any(imp == "cordis" or imp.startswith("cordis.") for imp in imports) else set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
            val = node.value
            if val in CLAUDE_NATIVE_FIELDS or val in CORDIS_NATIVE_FIELDS or (val == "tool_name" and module not in DESCRIPTOR_TOOL_NAME_MODS):
                hits.add(val)
    return sorted(hits)


def _p00_10_audit(root: Path) -> list[dict[str, str]]:
    hooks_p, onb_p = root / "architect_framework" / "interfaces" / "hooks.py", root / "architect_framework" / "interfaces" / "cli" / "onboarding.py"
    scope_p = root / "architect_framework" / "interfaces" / "hook_scope.py"
    hooks_ok = not hooks_p.is_file() or "GUARDED_TOOL_NAMES" not in hooks_p.read_text(encoding="utf-8", errors="replace")
    onb_ok = not onb_p.is_file() or "-m architect_framework.interfaces.mcp.server" not in onb_p.read_text(encoding="utf-8", errors="replace")
    native_ok = (not hooks_p.is_file() or "delegationDepth" not in hooks_p.read_text(encoding="utf-8", errors="replace")) and (not scope_p.is_file() or '"tool_input"' not in scope_p.read_text(encoding="utf-8", errors="replace"))
    return [
        {"item": "interfaces/hooks.py GUARDED_TOOL_NAMES", "status": "EMPTIED" if hooks_ok else "VIOLATION", "reason": "Removed in P02-25; write_tools read from descriptor via hook_protocol" if hooks_ok else "GUARDED_TOOL_NAMES still present"},
        {"item": "interfaces/hooks.py & hook_scope.py native payload fields", "status": "EMPTIED" if native_ok else "VIOLATION", "reason": "Removed in P10-03; native fields stop at interfaces/hook_protocol.py" if native_ok else "Tracked in KNOWN_VIOLATIONS under native-payload-adapter-only for P10-03 cleanup"},
        {"item": "interfaces/hook_scope.py POSIX shell target parser", "status": "REASON", "reason": "Best-effort pre-hook check with Windows/cmd verb tokens; job_complete PathGuard + audit enforce boundary (SPEC_05 S05.6)"},
        {"item": "interfaces/cli/onboarding.py hard-coded mcp.server module", "status": "EMPTIED" if onb_ok else "VIOLATION", "reason": "Removed; configure_harness resolves install mode from HarnessRegistry" if onb_ok else "Hard-coded -m architect_framework.interfaces.mcp.server still present"},
        {"item": "application/dispatch_strategy.py workflow docstring & shapes", "status": "REASON", "reason": "Runtime dispatch is descriptor-driven via call_shape; docstring cites DSH workflow only as an example"},
    ]


def _init_has_code(tree: ast.AST) -> bool:
    for s in getattr(tree, "body", ()):
        if isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant) and isinstance(s.value.value, str):
            continue
        if isinstance(s, (ast.Import, ast.ImportFrom)) or (isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name) and s.target.id == "BOOTSTRAP_ERROR"):
            continue
        if isinstance(s, ast.Assign) and all(isinstance(t, ast.Name) and t.id in ("__all__", "__version__", "BOOTSTRAP_ERROR") for t in s.targets):
            continue
        return True
    return False


def _unreachable_modules(parsed: dict[str, tuple[str, bool, ast.AST]]) -> list[tuple[str, str]]:
    """SPEC_15 S15.9 reachability walk; __init__ re-exports do not count as uses; no allowlist."""
    init_exports: dict[tuple[str, str], str] = {}
    exec_inits: list[str] = []
    for mod, (_rel, is_init, tree) in parsed.items():
        if not is_init:
            continue
        if _init_has_code(tree):
            exec_inits.append(mod)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                base = _resolve_from(mod, True, node.level, node.module)
                for alias in node.names:
                    cand = f"{base}.{alias.name}"
                    if cand in parsed or base in parsed:
                        init_exports[(mod, alias.asname or alias.name)] = cand if cand in parsed else base
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name in parsed:
                        init_exports[(mod, (alias.asname or alias.name).split(".")[0])] = alias.name

    def resolve_export(pkg: str, symbol: str) -> str | None:
        seen, cur = set(), (pkg, symbol)
        while cur in init_exports and cur not in seen:
            seen.add(cur)
            tgt = init_exports[cur]
            if tgt in parsed and not parsed[tgt][1]:
                return tgt
            cur = (tgt, symbol)
        return init_exports.get((pkg, symbol))

    def edges(mod: str) -> set[str]:
        _, is_init, tree = parsed[mod]
        out: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                out.update(a.name for a in node.names if a.name in parsed)
            elif isinstance(node, ast.ImportFrom):
                base = _resolve_from(mod, is_init, node.level, node.module)
                if not base:
                    continue
                for alias in node.names:
                    cand = f"{base}.{alias.name}"
                    tgt = cand if cand in parsed else resolve_export(base, alias.name)
                    if tgt and tgt in parsed:
                        out.add(tgt)
                    elif base in parsed:
                        out.add(base)
            elif isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in parsed:
                out.add(node.value)
        return out

    visited: set[str] = set()
    queue = deque([ep for ep in (*ENTRY_POINTS, *exec_inits) if ep in parsed])
    while queue:
        cur = queue.popleft()
        if cur not in visited:
            visited.add(cur)
            queue.extend(nxt for nxt in edges(cur) if nxt not in visited)
    return [(rel, mod) for mod, (rel, is_init, _t) in sorted(parsed.items()) if not is_init and mod not in visited]


def _validate_contract(root: Path, rules: list[dict[str, Any]], declared_packages: Any, consumers: list[Any], private_flag: Any) -> tuple[list[str], set[str]]:
    errors: list[str] = []
    if private_flag not in ("forbidden", "allowed"):
        errors.append(f"private_cross_package_imports must be 'forbidden' or 'allowed', got {private_flag!r}")
    for consumer in consumers:
        if not (root / str(consumer)).is_file():
            errors.append(f"declared consumer does not exist: {consumer}")
    real_packages = actual_packages(root)
    declared_dirs = {name for name in declared_packages if name != "root"}
    errors.extend(f"declared package has no directory: {PACKAGE_ROOT}/{n}" for n in sorted(declared_dirs - real_packages - OPTIONAL_PACKAGES))
    errors.extend(f"package directory is not declared in packages: {PACKAGE_ROOT}/{n}" for n in sorted(real_packages - declared_dirs))
    if "root" not in declared_packages:
        errors.append("packages.root must declare the package bootstrap modules")
    rule_ids: set[str] = set(EXTRA_FITNESS_RULES)
    for rule in rules:
        rid = str(rule.get("id") or "")
        if not rid:
            errors.append("rule without an id")
            continue
        if rid in rule_ids:
            errors.append(f"duplicate rule id: {rid}")
        rule_ids.add(rid)
        if not isinstance(rule.get("sources"), list) or not rule.get("sources"):
            errors.append(f"rule {rid} has no sources")
        if not isinstance(rule.get("forbidden"), list) or not rule.get("forbidden"):
            errors.append(f"rule {rid} has no forbidden entries")
    return errors, rule_ids


def check(root: Path, contract: dict[str, Any] | None = None) -> dict[str, Any]:
    contract = contract or DEFAULT_CONTRACT
    rules = contract.get("rules") or []
    declared_packages = contract.get("packages") or ()
    known_violations = contract.get("known_violations") or []
    private_flag = contract.get("private_cross_package_imports")
    contract_errors, rule_ids = _validate_contract(root, rules, declared_packages, contract.get("consumers") or [], private_flag)
    violations: list[dict[str, str]] = []
    observed_known: list[dict[str, str]] = []
    scanned: list[str] = []
    parsed_shipped: dict[str, tuple[str, bool, ast.AST]] = {}

    def record(rule_id: str, rel: str, mod: str, imp: str, forbidden: str, *, allow_known: bool = True) -> None:
        rec = {"rule": rule_id, "source": rel, "module": mod, "import": imp, "forbidden": forbidden}
        (observed_known if allow_known else violations).append(rec)

    for _path, rel, module, file_pkg, is_init in iter_modules(root):
        scanned.append(rel)
        try:
            tree = ast.parse(_path.read_text(encoding="utf-8", errors="replace"), filename=rel)
        except SyntaxError as exc:
            contract_errors.append(f"cannot parse {rel}: {exc}")
            continue
        is_console_file = bool(CONSOLE_FILE_RE.match(rel))
        if not is_console_file:
            parsed_shipped[module] = (rel, is_init, tree)
        docs, imports = _docstring_ids(tree), imported_modules(tree, module, is_init)
        for rule in rules:
            rid = str(rule.get("id"))
            if (rid == "no-console-import" and is_console_file) or not any(matches(module, str(s)) for s in (rule.get("sources") or [])):
                continue
            if any(matches(module, str(e)) for e in (rule.get("except") or [])):
                continue
            forbidden = [str(f) for f in (rule.get("forbidden") or [])]
            for imported in sorted(imports):
                if imported.startswith(PACKAGE_ROOT + ".") and not self_import_ok(imported, module, file_pkg):
                    continue
                for pref in forbidden:
                    if matches(imported, pref):
                        record(rid, rel, module, imported, pref)
                        break
        if matches(module, "architect_framework.domain"):
            for imported in sorted(imports):
                top = imported.split(".", 1)[0]
                if top and top != PACKAGE_ROOT and top not in STDLIB_PLUS_JSONSCHEMA:
                    record("domain-pure", rel, module, imported, top)
        if not is_console_file:
            for c_imp in sorted(_console_from_imports(tree, module, is_init)):
                record("no-console-import", rel, module, c_imp, c_imp)
            if matches(module, "architect_framework.application") and _yaml_calls_in_ast(tree) and "yaml" not in imports:
                record("application-no-yaml", rel, module, "yaml", "yaml")
            for tok in _native_payload_hits(tree, docs, rel, module, imports):
                record("native-payload-adapter-only", rel, module, tok, tok)
            if rel != "architect_framework/application/workspace_layout.py" and any(isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs and AAF_SUBPATH_RE.search(n.value) for n in ast.walk(tree)):
                record("layout-authority", rel, module, ".aaf/", ".aaf/")
            for n in ast.walk(tree):
                if isinstance(n, ast.Constant) and id(n) not in docs:
                    if isinstance(n.value, str) and n.value in TAXONOMY_MARKERS:
                        record("no-taxonomy-in-code", rel, module, n.value, n.value, allow_known=False)
                    elif isinstance(n.value, int) and not isinstance(n.value, bool) and n.value == 296 and ("onboard" in rel or "skill_bridge" in rel):
                        record("no-taxonomy-in-code", rel, module, "296", "296", allow_known=False)
                elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store) and n.id in WORD_LIST_TARGETS:
                    record("no-word-lists", rel, module, n.id, n.id, allow_known=False)
        if private_flag == "forbidden":
            for target, name in private_names(tree, module, is_init):
                if target and target.startswith(PACKAGE_ROOT + ".") and package_of(target) != file_pkg:
                    record(PRIVATE_CROSS_PACKAGE_RULE, rel, module, f"{target}.{name}", name)

    if (integ_dir := root / "integrations").is_dir():
        for jpath in sorted(integ_dir.rglob("*")):
            if jpath.is_file() and jpath.suffix in (".js", ".ts", ".mjs", ".cjs") and not (jrel := jpath.relative_to(root).as_posix()).startswith("integrations/dsh/"):
                jtext = jpath.read_text(encoding="utf-8", errors="replace")
                if hit := next((t for t in sorted(CORDIS_NATIVE_FIELDS) if t in jtext), None):
                    record("native-payload-adapter-only", jrel, jrel, hit, hit, allow_known=False)

    for unreached_rel, unreached_mod in _unreachable_modules(parsed_shipped):
        record("no-unreachable-module", unreached_rel, unreached_mod, unreached_mod, "no-allowlist", allow_known=False)

    p00_10_audit = _p00_10_audit(root)
    for item in p00_10_audit:
        if item["status"] == "VIOLATION" and item["item"].endswith("GUARDED_TOOL_NAMES"):
            record("native-payload-adapter-only", "architect_framework/interfaces/hooks.py", "architect_framework.interfaces.hooks", "GUARDED_TOOL_NAMES", "GUARDED_TOOL_NAMES", allow_known=False)
        elif item["status"] == "VIOLATION" and "mcp.server" in item["item"]:
            record("native-payload-adapter-only", "architect_framework/interfaces/cli/onboarding.py", "architect_framework.interfaces.cli.onboarding", "mcp.server", "mcp.server", allow_known=False)

    known_keys = {private_key(v) for v in known_violations}
    matched_known, seen_v = [], set()
    for rec in observed_known:
        key = private_key(rec)
        if key in known_keys:
            matched_known.append(rec)
        elif key not in seen_v:
            seen_v.add(key)
            violations.append(rec)
    for entry in known_violations:
        if not any(private_key(obs) == private_key(entry) for obs in matched_known):
            contract_errors.append("stale known_violations entry no longer occurs: " + json.dumps({k: entry.get(k) for k in ("rule", "source", "import")}, sort_keys=True))

    ok = not violations and not contract_errors
    return {
        "status": "PASS" if ok else "FAIL", "contract": CONTRACT_SOURCE, "scanned_modules": len(scanned),
        "declared_packages": sorted(declared_packages), "rules": sorted(rule_ids), "violations": violations,
        "known_violations_observed": matched_known, "current_violations": [*matched_known, *violations],
        "p00_10_audit": p00_10_audit, "contract_errors": contract_errors,
    }


def self_import_ok(imported: str, module: str, file_pkg: str) -> bool:
    """Only scan imports of modules that belong to this repository package."""
    return imported == PACKAGE_ROOT or imported.startswith(PACKAGE_ROOT + ".")


def private_key(record: dict[str, Any]) -> tuple[str, str, str]:
    return (str(record.get("rule") or PRIVATE_CROSS_PACKAGE_RULE), str(record.get("source") or ""), str(record.get("import") or ""))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", default=str(ROOT), help="repository root (default: script parent)")
    parser.add_argument("--json", action="store_true", help="emit the full JSON report")
    parser.add_argument("--quiet", action="store_true", help="only print the final verdict line")
    args = parser.parse_args(argv)
    report = check(Path(args.root).resolve())
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        if not args.quiet:
            print(f"contract     : {report['contract']}\nmodules      : {report['scanned_modules']}")
            print(f"rules        : {', '.join(report['rules'])}\npackages     : {', '.join(report['declared_packages'])}")
            for record in report["known_violations_observed"]:
                print(f"known        : {record['rule']} {record['source']} -> {record['import']}")
            for error in report["contract_errors"]:
                print(f"contract-err : {error}", file=sys.stderr)
            for record in report["violations"]:
                print(f"violation    : {record['rule']} {record['source']} imports {record['import']} (forbidden: {record['forbidden']})", file=sys.stderr)
        print(f"IMPORT_CONTRACTS={report['status']}")
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
