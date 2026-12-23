"""Pure AST and structural zero-heuristic invariant evaluators (SPEC_13 S13.5, SPEC_15 S15.1, P08-05).

Ported from v4 `structural/zero_heuristic_rules.py` and `structural/audit_v18_zero_heuristic.py`
for v1.0.0. Constants live in `scripts/zero_heuristic_constants.py` (D-29; no YAML contract).
Retired v4 rules (`ZH-DISPLAY`, `ZH-SLICE`, YAML gate-suppressions, and deleted v4 contract
checks) are intentionally omitted.
"""

from __future__ import annotations

import ast
from dataclasses import asdict, dataclass
from typing import Any

from scripts.zero_heuristic_constants import (
    AMBIENT_FORBIDDEN_LITERALS,
    AMBIENT_STRICT_PREFIXES,
    BANNED_FIRST_ITEM_SUBSCRIPTS,
    BANNED_IDENTIFIERS,
    BANNED_NAME_SUBSTRINGS,
    BANNED_PARAMS,
    CLEAN_LAYERS,
    DECIDED_MODEL_PATH,
    DECIDED_RETURN_MARKER,
    DECISION_ENTRYPOINTS,
    DOMAIN_FORBIDDEN_IMPORT_PREFIXES,
    DOMAIN_FORBIDDEN_OS_ATTRS,
    DOMAIN_FORBIDDEN_THIRD_PARTY,
    DYNAMIC_IMPORT_CALLABLES,
    FORBIDDEN_CLASS_SUFFIX,
    GATEWAY_ALLOWED_PREFIXES,
    GATEWAY_FORBIDDEN_MODULE_FRAGMENTS,
    GATEWAY_FORBIDDEN_SYMBOLS,
    HOLLOW_CLASS_SUFFIXES,
    HOLLOW_EXEMPT_BASES,
    HOST_SDK_ROOTS,
    IGNORED_RESULT_METHODS,
    INNER_FORBIDDEN_SYS_ATTRS,
    LAZY_IMPORT_PATH,
    MAX_ROUTER_STRING_ITEMS,
    MINT_ALLOWED_PREFIXES,
    MINT_CONSTRUCTORS,
    NETWORK_ALLOWED_PREFIXES,
    NETWORK_CLIENT_MODULES,
    NETWORK_CLIENT_ROOTS,
    NETWORK_FORBIDDEN_CALLS,
    REPLACE_FORBIDDEN_KEYWORDS,
    ROUTER_FILES,
    RULE_DEFINITION_PATH,
    SWALLOWED_EXCEPT_TYPES,
    TEST_DOUBLE_SYMBOLS,
    URLLIB_PURE_PATH_HELPERS,
    V18_FAKE_FALLBACK_IDS,
    V18_FAKE_SOURCE_STRING,
    V18_FORBIDDEN_REGEX_TOKENS,
    V18_HEURISTIC_TOKENS,
    V18_INLINE_TUPLE_ANYWHERE_MIN,
    V18_INLINE_TUPLE_STRICT_PREFIXES,
    V18_REGEX_CALLS,
    V18_TEXT_FOLD_METHODS,
)


@dataclass(frozen=True)
class Violation:
    """Single deterministic zero-heuristic specification violation."""

    spec_id: str
    code: str
    json_path: str
    message: str
    remediation_hint: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize `Violation` to a dictionary."""
        return asdict(self)


@dataclass(frozen=True)
class ModuleSource:
    """Repository-relative path and Python source text evaluated by `ZeroHeuristicModuleSpec`."""

    rel_path: str
    source: str


@dataclass(frozen=True)
class InvariantFinding:
    """Single deterministic zero-heuristic violation emitted for a module or repository."""

    code: str
    path: str
    line: int
    message: str

    def render(self) -> str:
        """Render finding in `CODE path:line: message` format."""
        where = f"{self.path}:{self.line}" if self.line else self.path
        return f"{self.code} {where}: {self.message}"

    def to_violation(self) -> Violation:
        """Convert to a `Violation` for `InvariantReport`."""
        locator = f"{self.path}:{self.line}" if self.line else self.path
        return Violation(
            spec_id="ZERO_HEURISTIC",
            code=self.code,
            json_path=locator,
            message=self.message,
        )


def _call_name(node: ast.Call) -> str:
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return ""


def _under(rel_path: str, prefixes: tuple[str, ...]) -> bool:
    return any(rel_path.startswith(prefix) for prefix in prefixes)


def _is_package_init(rel_path: str) -> bool:
    return rel_path == "__init__.py" or rel_path.removesuffix("/__init__.py") != rel_path


def _resolve_import_from_base(node: ast.ImportFrom, rel: str) -> str:
    """Resolve an `ast.ImportFrom` module target (including relative `node.level`) to a dotted name."""
    if not node.level:
        return node.module or ""
    is_init = _is_package_init(rel)
    mod_path = rel[:-3] if rel.endswith(".py") else rel
    module = mod_path.replace("/", ".")
    if is_init:
        module = module[: -len(".__init__")] if module.endswith(".__init__") else module
        package_parts = module.split(".") if module else []
    else:
        package_parts = module.rsplit(".", 1)[0].split(".") if "." in module else []
    keep = len(package_parts) - (node.level - 1)
    parts = package_parts[:keep] if keep > 0 else []
    if node.module:
        parts = parts + node.module.split(".")
    return ".".join(parts)


def _is_swallow_body(body: list[ast.stmt]) -> bool:
    if len(body) != 1:
        return False
    stmt = body[0]
    if isinstance(stmt, (ast.Pass, ast.Continue)):
        return True
    return isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and stmt.value.value is Ellipsis


def _has_text_fold_call(node: ast.AST) -> bool:
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute):
            if sub.func.attr in V18_TEXT_FOLD_METHODS:
                return True
    return False


def _uses_token_matching(elt: ast.AST, target: ast.AST) -> bool:
    if not isinstance(target, ast.Name):
        return False
    var = target.id
    for sub in ast.walk(elt):
        if isinstance(sub, ast.Compare) and isinstance(sub.left, ast.Name) and sub.left.id == var:
            if any(isinstance(op, (ast.In, ast.NotIn)) for op in sub.ops):
                return True
        if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute):
            if sub.func.attr in {"startswith", "endswith", "find", "count"} and any(
                isinstance(arg, ast.Name) and arg.id == var for arg in sub.args
            ):
                return True
    return False


def exports_forbidden_gateway_symbols(tree: ast.AST) -> bool:
    """Return True if an AST imports or binds a forbidden legacy gateway symbol."""
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and any(
            alias.name in GATEWAY_FORBIDDEN_SYMBOLS or (alias.asname or "") in GATEWAY_FORBIDDEN_SYMBOLS
            for alias in node.names
        ):
            return True
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id in GATEWAY_FORBIDDEN_SYMBOLS
            for target in node.targets
        ):
            return True
    return False


def _naming_findings(node: ast.AST, rel: str, is_router: bool) -> list[InvariantFinding]:
    out: list[InvariantFinding] = []
    line = getattr(node, "lineno", 0)
    if isinstance(node, (ast.Assign, ast.AnnAssign)):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        for target in targets:
            if not isinstance(target, ast.Name):
                continue
            if any(sub in target.id.upper() for sub in BANNED_NAME_SUBSTRINGS):
                out.append(InvariantFinding("ZH-STOPWORD", rel, line, f"forbidden stopword collection {target.id!r}"))
            elif is_router and target.id != "__all__":
                container: ast.expr | None = None
                if isinstance(node.value, (ast.Set, ast.List, ast.Tuple)):
                    container = node.value
                elif (
                    isinstance(node.value, ast.Call)
                    and isinstance(node.value.func, ast.Name)
                    and node.value.func.id in {"frozenset", "set", "list", "tuple"}
                    and len(node.value.args) == 1
                    and isinstance(node.value.args[0], (ast.Set, ast.List, ast.Tuple))
                ):
                    container = node.value.args[0]
                if isinstance(container, (ast.Set, ast.List, ast.Tuple)):
                    strings = [
                        elt for elt in container.elts if isinstance(elt, ast.Constant) and isinstance(elt.value, str)
                    ]
                    if len(strings) > MAX_ROUTER_STRING_ITEMS:
                        out.append(InvariantFinding("ZH-ROUTER-LIST", rel, line, f"static keyword list {target.id!r} in a router"))
    elif isinstance(node, ast.Name):
        if isinstance(node.ctx, ast.Load) and any(sub in node.id.upper() for sub in BANNED_NAME_SUBSTRINGS):
            out.append(InvariantFinding("ZH-STOPWORD", rel, line, f"forbidden stopword reference {node.id!r}"))
        if node.id in BANNED_IDENTIFIERS:
            out.append(InvariantFinding("ZH-BANNED-IDENT", rel, line, f"forbidden fake scorer/synthesizer {node.id!r}"))
    elif isinstance(node, ast.Attribute) and node.attr in BANNED_IDENTIFIERS:
        out.append(InvariantFinding("ZH-BANNED-IDENT", rel, line, f"forbidden fake scorer/synthesizer {node.attr!r}"))
    elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        if node.name in BANNED_IDENTIFIERS:
            out.append(InvariantFinding("ZH-BANNED-IDENT", rel, line, f"forbidden fake scorer/synthesizer {node.name!r}"))
        for arg in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs):
            if arg.arg in BANNED_PARAMS:
                out.append(InvariantFinding("ZH-BANNED-PARAM", rel, line, f"forbidden parameter {arg.arg!r} in {node.name!r}"))
    elif (
        isinstance(node, ast.Subscript)
        and isinstance(node.value, ast.Name)
        and node.value.id in BANNED_FIRST_ITEM_SUBSCRIPTS
        and isinstance(node.slice, ast.Constant)
        and node.slice.value == 0
    ):
        out.append(InvariantFinding("ZH-FALLBACK-INDEX", rel, line, f"first-candidate fallback `{node.value.id}[0]`"))
    elif is_router and isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Mult, ast.Add)):
        if any(isinstance(side, ast.Constant) and isinstance(side.value, float) for side in (node.left, node.right)):
            out.append(InvariantFinding("ZH-FLOAT-WEIGHT", rel, line, f"float weight `{ast.unparse(node)}` in a router"))
    return out


def _isolation_findings(node: ast.AST, rel: str, reexporters: frozenset[str]) -> list[InvariantFinding]:
    llm_ok = _under(rel, GATEWAY_ALLOWED_PREFIXES)
    net_ok = _under(rel, NETWORK_ALLOWED_PREFIXES)
    line = getattr(node, "lineno", 0)
    out: list[InvariantFinding] = []

    def check_module(mod: str, imported_names: tuple[str, ...] = ()) -> None:
        root_mod = mod.split(".", 1)[0]
        if root_mod in HOST_SDK_ROOTS:
            out.append(InvariantFinding("ZH-GATEWAY", rel, line, f"forbidden host SDK import {mod!r}"))
        elif not llm_ok:
            candidates = (mod, *(f"{mod}.{name}" for name in imported_names))
            if any(
                any(frag in cand for frag in GATEWAY_FORBIDDEN_MODULE_FRAGMENTS) or cand in reexporters
                for cand in candidates
            ):
                out.append(InvariantFinding("ZH-GATEWAY", rel, line, f"LLM/JEV import {mod!r} outside infrastructure/llm/"))
        if not net_ok:
            if mod == "urllib.request":
                if not imported_names or any(name not in URLLIB_PURE_PATH_HELPERS for name in imported_names):
                    out.append(InvariantFinding("ZH-NETWORK", rel, line, f"network client import {mod!r} outside infrastructure/"))
            elif mod == "urllib" and "request" in imported_names:
                out.append(InvariantFinding("ZH-NETWORK", rel, line, "network client import 'urllib.request' outside infrastructure/"))
            elif mod == "http" and "client" in imported_names:
                out.append(InvariantFinding("ZH-NETWORK", rel, line, "network client import 'http.client' outside infrastructure/"))
            elif mod in NETWORK_CLIENT_MODULES or root_mod in NETWORK_CLIENT_ROOTS:
                out.append(InvariantFinding("ZH-NETWORK", rel, line, f"network client import {mod!r} outside infrastructure/"))

    if isinstance(node, ast.ImportFrom):
        base = _resolve_import_from_base(node, rel)
        if base:
            check_module(base, tuple(alias.name for alias in node.names))
        if not llm_ok:
            for alias in node.names:
                if alias.name in GATEWAY_FORBIDDEN_SYMBOLS or (alias.asname or "") in GATEWAY_FORBIDDEN_SYMBOLS:
                    out.append(InvariantFinding("ZH-GATEWAY", rel, line, f"import/re-export of {alias.name!r} outside infrastructure/llm/"))
    elif isinstance(node, ast.Import):
        for alias in node.names:
            check_module(alias.name)
    elif isinstance(node, ast.Assign) and not llm_ok:
        for target in node.targets:
            if isinstance(target, ast.Name) and target.id in GATEWAY_FORBIDDEN_SYMBOLS:
                out.append(InvariantFinding("ZH-GATEWAY", rel, line, f"alias/re-export {target.id!r} outside infrastructure/llm/"))
    elif isinstance(node, ast.Call):
        fn = ast.unparse(node.func)
        if fn in DYNAMIC_IMPORT_CALLABLES:
            first = node.args[0] if node.args else next((kw.value for kw in node.keywords if kw.arg == "name"), None)
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                target = first.value
                if target.split(".", 1)[0] in HOST_SDK_ROOTS:
                    out.append(InvariantFinding("ZH-GATEWAY", rel, line, f"dynamic host SDK import {fn}({target!r})"))
                elif not llm_ok and (
                    any(frag in target for frag in GATEWAY_FORBIDDEN_MODULE_FRAGMENTS) or target in reexporters
                ):
                    out.append(InvariantFinding("ZH-GATEWAY", rel, line, f"dynamic import {fn}({target!r})"))
        if not llm_ok and _call_name(node) in GATEWAY_FORBIDDEN_SYMBOLS:
            out.append(InvariantFinding("ZH-GATEWAY", rel, line, f"direct {fn} instantiation outside infrastructure/llm/"))
        if not net_ok and fn in NETWORK_FORBIDDEN_CALLS:
            out.append(InvariantFinding("ZH-NETWORK", rel, line, f"network call {fn}(...) outside infrastructure/"))
    return out


def _decision_findings(node: ast.AST, rel: str) -> list[InvariantFinding]:
    line = getattr(node, "lineno", 0)
    out: list[InvariantFinding] = []
    kernel = _under(rel, MINT_ALLOWED_PREFIXES) or rel == DECIDED_MODEL_PATH
    if isinstance(node, ast.Call):
        name = _call_name(node)
        if name in MINT_CONSTRUCTORS and not kernel:
            out.append(InvariantFinding("ZH-MINT", rel, line, f"{name}(...) constructed outside application/kernel/"))
        if name == "replace" and node.args:
            first = ast.unparse(node.args[0]).lower()
            if "decided" in first or any(kw.arg in REPLACE_FORBIDDEN_KEYWORDS for kw in node.keywords):
                out.append(InvariantFinding("ZH-MINT", rel, line, f"dataclasses.replace on a Decided value `{ast.unparse(node)}`"))
    elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in DECISION_ENTRYPOINTS:
        ret = ast.unparse(node.returns) if node.returns is not None else ""
        if DECIDED_RETURN_MARKER not in ret:
            out.append(InvariantFinding("ZH-DECISION-RETURN", rel, line, f"entrypoint {node.name!r} must return Decided[...], got {ret!r}"))
    return out


def _ambient_findings(node: ast.AST, rel: str) -> list[InvariantFinding]:
    line = getattr(node, "lineno", 0)
    out: list[InvariantFinding] = []
    in_domain = rel.startswith("architect_framework/domain/")
    in_app = rel.startswith("architect_framework/application/")
    if isinstance(node, ast.ImportFrom) and not node.level:
        if in_domain and node.module == "os":
            for alias in node.names:
                if alias.name in DOMAIN_FORBIDDEN_OS_ATTRS:
                    out.append(InvariantFinding("ZH-AMBIENT-ENV", rel, line, f"`from os import {alias.name}` in domain/"))
        if (in_domain or in_app) and node.module == "sys":
            for alias in node.names:
                if alias.name in INNER_FORBIDDEN_SYS_ATTRS and not (rel == LAZY_IMPORT_PATH and alias.name == "modules"):
                    out.append(InvariantFinding("ZH-AMBIENT-ENV", rel, line, f"`from sys import {alias.name}` in an inner layer"))
    elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        if in_domain and node.value.id == "os" and node.attr in DOMAIN_FORBIDDEN_OS_ATTRS:
            out.append(InvariantFinding("ZH-AMBIENT-ENV", rel, line, f"`os.{node.attr}` in domain/"))
        if (in_domain or in_app) and node.value.id == "sys" and node.attr in INNER_FORBIDDEN_SYS_ATTRS:
            if not (rel == LAZY_IMPORT_PATH and node.attr == "modules"):
                out.append(InvariantFinding("ZH-AMBIENT-ENV", rel, line, f"`sys.{node.attr}` in an inner layer"))
    elif (
        rel != RULE_DEFINITION_PATH
        and _under(rel, AMBIENT_STRICT_PREFIXES)
        and isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and node.value in AMBIENT_FORBIDDEN_LITERALS
    ):
        out.append(InvariantFinding("ZH-AMBIENT-LITERAL", rel, line, f"ambient mode literal {node.value!r} in inner layer"))
    return out


def _runtime_and_structure_findings(node: ast.AST, rel: str) -> list[InvariantFinding]:
    line = getattr(node, "lineno", 0)
    out: list[InvariantFinding] = []
    check_layer = rel.startswith("architect_framework/domain/") or rel == RULE_DEFINITION_PATH
    if isinstance(node, ast.ImportFrom):
        for alias in node.names:
            if alias.name in TEST_DOUBLE_SYMBOLS or (alias.asname or "") in TEST_DOUBLE_SYMBOLS:
                out.append(InvariantFinding("ZH-TEST-DOUBLE", rel, line, f"{alias.name!r} imported in production code"))
    elif isinstance(node, ast.Name) and node.id in TEST_DOUBLE_SYMBOLS:
        out.append(InvariantFinding("ZH-TEST-DOUBLE", rel, line, f"{node.id!r} referenced in production code"))
    elif isinstance(node, ast.ExceptHandler) and _is_swallow_body(node.body):
        if node.type is None:
            out.append(InvariantFinding("ZH-SWALLOWED-EXCEPT", rel, line, "bare `except:` swallowed"))
        else:
            caught = {
                ast.unparse(exc)
                for exc in (node.type.elts if isinstance(node.type, ast.Tuple) else [node.type])
            }
            matched = sorted(caught & SWALLOWED_EXCEPT_TYPES)
            if matched:
                out.append(InvariantFinding("ZH-SWALLOWED-EXCEPT", rel, line, f"{matched} swallowed"))
    elif isinstance(node, ast.ClassDef):
        if node.name.endswith(FORBIDDEN_CLASS_SUFFIX):
            out.append(InvariantFinding("ZH-CLASS-SUFFIX", rel, line, f"forbidden {FORBIDDEN_CLASS_SUFFIX} class {node.name!r}"))
        if node.name.endswith(HOLLOW_CLASS_SUFFIXES):
            is_dc = any(ast.unparse(dec).split("(", 1)[0].endswith("dataclass") for dec in node.decorator_list)
            bases = {ast.unparse(base) for base in node.bases}
            has_methods = any(
                isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)) and member.name != "__init__"
                for member in node.body
            )
            if not (is_dc or has_methods or (bases & HOLLOW_EXEMPT_BASES)):
                out.append(InvariantFinding("ZH-HOLLOW", rel, line, f"class {node.name!r} has no method beyond __init__"))
    elif isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "_" for target in node.targets):
        if isinstance(node.value, (ast.Tuple, ast.Name)):
            out.append(InvariantFinding("ZH-DUMMY-ASSIGN", rel, line, f"dummy assignment `_ = {ast.unparse(node.value)}`"))
    elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Attribute):
        if node.value.func.attr in IGNORED_RESULT_METHODS:
            out.append(InvariantFinding("ZH-IGNORED-RESULT", rel, line, f"ignored result of `{ast.unparse(node.value)}`"))

    if check_layer and isinstance(node, (ast.Import, ast.ImportFrom)):
        if isinstance(node, ast.ImportFrom):
            base = _resolve_import_from_base(node, rel)
            mods = [base] + ([f"{base}.{alias.name}" for alias in node.names if alias.name != "*"] if base else [])
        else:
            mods = [alias.name for alias in node.names]
        for mod in mods:
            root_mod = mod.split(".", 1)[0]
            if root_mod in DOMAIN_FORBIDDEN_THIRD_PARTY or any(
                mod == pref or mod.startswith(f"{pref}.") for pref in DOMAIN_FORBIDDEN_IMPORT_PREFIXES
            ):
                out.append(InvariantFinding("ZH-LAYER", rel, line, f"upward/impure import `{mod}` inside domain/"))
    return out


def _v18_findings(node: ast.AST, rel: str) -> list[InvariantFinding]:
    line = getattr(node, "lineno", 0)
    out: list[InvariantFinding] = []
    if isinstance(node, ast.Call):
        fn = ast.unparse(node.func)
        if fn in V18_REGEX_CALLS and node.args:
            arg0 = node.args[0]
            if isinstance(arg0, ast.Constant) and isinstance(arg0.value, str):
                for token in V18_FORBIDDEN_REGEX_TOKENS:
                    if token in arg0.value:
                        out.append(InvariantFinding("ZH-V18-REGEX", rel, line, f"forbidden semantic regex pattern {token!r}"))
        if fn in {"any", "all"}:
            strict_layer = _under(rel, V18_INLINE_TUPLE_STRICT_PREFIXES)
            for arg in node.args:
                if not isinstance(arg, (ast.GeneratorExp, ast.ListComp)):
                    continue
                folded = _has_text_fold_call(arg.elt)
                for gen in arg.generators:
                    if not _uses_token_matching(arg.elt, gen.target):
                        continue
                    if isinstance(gen.iter, (ast.Tuple, ast.List, ast.Set)):
                        str_elts = [
                            elt.value for elt in gen.iter.elts if isinstance(elt, ast.Constant) and isinstance(elt.value, str)
                        ]
                        if (
                            (strict_layer and len(str_elts) >= 2)
                            or (folded and len(str_elts) >= 2)
                            or len(str_elts) >= V18_INLINE_TUPLE_ANYWHERE_MIN
                        ):
                            preview = ", ".join(repr(s) for s in str_elts[:3])
                            out.append(
                                InvariantFinding(
                                    "ZH-V18-INLINE-TUPLE",
                                    rel,
                                    line,
                                    f"forbidden inline string-tuple heuristic {fn}(... in ({preview}, ...))",
                                )
                            )
    elif rel != RULE_DEFINITION_PATH and isinstance(node, ast.Constant) and isinstance(node.value, str):
        if node.value in V18_FAKE_FALLBACK_IDS:
            out.append(InvariantFinding("ZH-V18-FALLBACK-ID", rel, line, f"forbidden hardcoded fallback ID {node.value!r}"))
        if V18_FAKE_SOURCE_STRING in node.value:
            out.append(InvariantFinding("ZH-V18-FALLBACK-ID", rel, line, "forbidden hardcoded normative source string"))
        for token in V18_HEURISTIC_TOKENS:
            if token in node.value:
                out.append(InvariantFinding("ZH-V18-HEURISTIC-SYMBOL", rel, line, f"forbidden heuristic token {token!r}"))
    elif isinstance(node, ast.Name) and node.id in V18_HEURISTIC_TOKENS:
        out.append(InvariantFinding("ZH-V18-HEURISTIC-SYMBOL", rel, line, f"forbidden heuristic identifier {node.id!r}"))
    elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in V18_HEURISTIC_TOKENS:
        out.append(InvariantFinding("ZH-V18-HEURISTIC-SYMBOL", rel, line, f"forbidden heuristic function {node.name!r}"))
    return out


def check_module_source(
    source: str,
    rel_path: str,
    *,
    reexporters: frozenset[str] = frozenset(),
) -> tuple[InvariantFinding, ...]:
    """Run every module-level zero-heuristic and v18 AST rule on one Python source string."""
    rel = rel_path.replace("\\", "/")
    try:
        tree = ast.parse(source, filename=rel)
    except SyntaxError as exc:
        return (InvariantFinding("ZH-SYNTAX", rel, exc.lineno or 0, exc.msg),)

    findings: list[InvariantFinding] = []
    parts = rel.split("/")
    layer = parts[1] if len(parts) >= 3 else ""
    if layer in CLEAN_LAYERS and not _is_package_init(rel) and not ast.get_docstring(tree):
        findings.append(InvariantFinding("ZH-DOCSTRING", rel, 1, "missing module docstring in a Clean Architecture layer"))

    is_router = rel in ROUTER_FILES
    for node in ast.walk(tree):
        findings.extend(_naming_findings(node, rel, is_router))
        findings.extend(_isolation_findings(node, rel, reexporters))
        findings.extend(_decision_findings(node, rel))
        findings.extend(_ambient_findings(node, rel))
        findings.extend(_runtime_and_structure_findings(node, rel))
        findings.extend(_v18_findings(node, rel))

    findings.sort(key=lambda item: (item.path, item.line, item.code, item.message))
    return tuple(findings)
