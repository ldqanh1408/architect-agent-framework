"""P06-02 / P06-62 (CF-35): Single writer per state file and derived journal/blockers/envelopes (SPEC_02 S02.1)."""

from __future__ import annotations

import ast
from collections import defaultdict
import json
import tempfile
import unittest
from pathlib import Path
from typing import Iterable

import yaml

ROOT = Path(__file__).resolve().parents[1]
PKG_ROOT = ROOT / "architect_framework"
LAYOUT_PATH = ROOT / "contracts" / "workspace-layout.yml"

WRITE_TARGET_ARGS: dict[str, tuple[str | int, ...]] = {
    "atomic_write": (0,),
    "_atomic_write": (0,),
    "write_text": ("self",),
    "write_bytes": ("self",),
    "commit_files_idempotent": (1,),
    "commit_job_output_files": (),
    "append_journal": (0,),
    "write_receipt_file": (0,),
    "write_project_passport": (0,),
    "write_decision_record": (0,),
    "clear_stage_execution": (0,),
    "write_blocked_marker": (0,),
    "write_task_marker": (0,),
    "write_job_file": (0,),
    "clear_jev_blocked_marker": (0,),
    "_write_marker": (0,),
    "_append_jsonl": (0,),
    "_append": (0,),
    "write": ("self", 0),
    "unlink": ("self",),
    "rmtree": (0,),
    "copy2": (1,),
    "touch": ("self",),
    "RunJournal": (0,),
    "RunIndex": (0,),
}
WRITE_FUNCS = set(WRITE_TARGET_ARGS)
READ_FUNCS = {
    "read_state_json",
    "_read_json",
    "read_text",
    "read_bytes",
    "is_file",
    "exists",
    "is_dir",
    "load_source_facts",
}
IDENTITY_PATH_FUNCS = {"extended"}
LAYOUT_CALL_NAMES = {"layout_for", "path", "rel"}
LAYOUT_MODULE = "architect_framework/application/workspace_layout.py"


def _non_console_py_files() -> list[Path]:
    return sorted(
        p
        for p in PKG_ROOT.rglob("*.py")
        if "console" not in p.parts and "__pycache__" not in p.parts
    )


def _load_layout_paths() -> dict[str, str]:
    data = yaml.safe_load(LAYOUT_PATH.read_text(encoding="utf-8"))
    return {str(k): str(v) for k, v in (data.get("paths") or {}).items()}


def _call_name(call: ast.Call) -> str:
    fn = call.func
    if isinstance(fn, ast.Attribute):
        return fn.attr
    if isinstance(fn, ast.Name):
        return fn.id
    return ""


def _is_write_open(call: ast.Call) -> bool:
    if _call_name(call) != "open":
        return False
    mode_args: list[ast.AST] = []
    if isinstance(call.func, ast.Name):
        mode_args.extend(call.args[1:2])
    else:
        mode_args.extend(call.args[0:1])
    for kw in call.keywords:
        if kw.arg == "mode":
            mode_args.append(kw.value)
    return any(
        isinstance(arg, ast.Constant)
        and isinstance(arg.value, str)
        and any(ch in arg.value for ch in ("w", "a", "x", "+"))
        for arg in mode_args
    )


def _dotted_name(expr: ast.AST) -> str | None:
    if isinstance(expr, ast.Name):
        return expr.id
    if isinstance(expr, ast.Attribute):
        base = _dotted_name(expr.value)
        if base:
            return f"{base}.{expr.attr}"
    return None


def _add_set(mapping: dict, key: object, values: set) -> bool:
    if not values:
        return False
    bucket = mapping[key]
    before = len(bucket)
    bucket |= values
    return len(bucket) > before


def _call_arg_expr(call: ast.Call, pidx: int | None, pname: str) -> ast.AST | None:
    if pidx is not None and pidx < len(call.args):
        return call.args[pidx]
    for kw in call.keywords:
        if kw.arg == pname:
            return kw.value
    return None


def _detect_transparent_single_param_helpers(
    funcs: dict[tuple[str, str | None, str], ast.FunctionDef | ast.AsyncFunctionDef],
    classes: dict[tuple[str, str], ast.ClassDef],
    imports: dict[str, dict[str, tuple[str, str]]],
    key_set: set[str],
    static_files: dict[str, str],
) -> dict[tuple[str, str | None, str], tuple[int | None, str]]:
    """Structurally detect pure single-path helpers (no hardcoded names).

    A function is transparent for parameter ``p`` iff:
    - it performs no write call (directly or transitively through scanned callees),
    - it introduces no layout key / static layout file / ``layout_for`` call,
    - it accesses no ``self``/``cls`` state, globals, nested defs, imports, or context managers, and
    - every ``return`` statement returns a value derived solely from the same single parameter ``p``.
    """
    FuncId = tuple[str, str | None, str]

    def _direct_purity(fid: FuncId, fnode: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple[set[FuncId] | None, bool]:
        rel = fid[0]
        callees: set[FuncId] = set()
        for node in ast.walk(fnode):
            if node is not fnode and isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                return None, True
            if isinstance(
                node,
                (ast.Global, ast.Nonlocal, ast.Yield, ast.YieldFrom, ast.Import, ast.ImportFrom, ast.With, ast.AsyncWith),
            ):
                return None, True
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if node.value in key_set or node.value in static_files:
                    return None, True
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in ("self", "cls"):
                return None, True
            if isinstance(node, ast.Call):
                nm = _call_name(node)
                if nm in WRITE_FUNCS or _is_write_open(node) or nm == "layout_for":
                    return None, True
                fn = node.func
                if isinstance(fn, ast.Name):
                    if (rel, fn.id) in classes:
                        return None, True
                    imp = imports[rel].get(fn.id)
                    if imp and imp in classes:
                        return None, True
                    if (rel, None, fn.id) in funcs:
                        callees.add((rel, None, fn.id))
                    elif imp and (imp[0], None, imp[1]) in funcs:
                        if imp[0] == LAYOUT_MODULE:
                            return None, True
                        callees.add((imp[0], None, imp[1]))
                elif isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name):
                    recv_cls: tuple[str, str] | None = None
                    if (rel, fn.value.id) in classes:
                        recv_cls = (rel, fn.value.id)
                    else:
                        imp = imports[rel].get(fn.value.id)
                        if imp and imp in classes:
                            recv_cls = imp
                    if recv_cls is not None:
                        target = (recv_cls[0], recv_cls[1], fn.attr)
                        if target in funcs:
                            callees.add(target)
                        else:
                            return None, True
        return callees, False

    direct = {fid: _direct_purity(fid, fnode) for fid, fnode in funcs.items()}
    impure: set[FuncId] = {fid for fid, (_, is_bad) in direct.items() if is_bad}
    propagating = True
    while propagating:
        propagating = False
        for fid, (callees, is_bad) in direct.items():
            if fid in impure or is_bad or not callees:
                continue
            if any(cfid in impure for cfid in callees):
                impure.add(fid)
                propagating = True

    transparent: dict[FuncId, tuple[int | None, str]] = {}
    for fid, fnode in funcs.items():
        if fid in impure:
            continue
        pos_params = [a.arg for a in fnode.args.posonlyargs + fnode.args.args]
        offset = 1 if (fid[1] is not None and pos_params and pos_params[0] in ("self", "cls")) else 0
        user_pos = pos_params[offset:]
        kw_params = [a.arg for a in fnode.args.kwonlyargs]
        all_params = list(user_pos) + list(kw_params)
        if fnode.args.vararg:
            all_params.append(fnode.args.vararg.arg)
        if fnode.args.kwarg:
            all_params.append(fnode.args.kwarg.arg)
        if not all_params:
            continue

        returns = [n for n in ast.walk(fnode) if isinstance(n, ast.Return)]
        if not returns or any(r.value is None for r in returns):
            continue

        deps: dict[str, set[str]] = {p: {p} for p in all_params}

        def _expr_deps(expr: ast.AST) -> set[str]:
            out: set[str] = set()
            for sub in ast.walk(expr):
                if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load):
                    out |= deps.get(sub.id, set())
            return out

        def _bind_target(tgt: ast.AST, d: set[str]) -> bool:
            updated = False
            for sub in ast.walk(tgt):
                if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Store):
                    bucket = deps.setdefault(sub.id, set())
                    if not d.issubset(bucket):
                        bucket |= d
                        updated = True
            return updated

        stmts = [
            n
            for n in ast.walk(fnode)
            if isinstance(n, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.For, ast.AsyncFor, ast.NamedExpr))
        ]
        for _ in range(10):
            changed = False
            for stmt in stmts:
                if isinstance(stmt, ast.Assign):
                    d = _expr_deps(stmt.value)
                    for tgt in stmt.targets:
                        changed |= _bind_target(tgt, d)
                elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
                    changed |= _bind_target(stmt.target, _expr_deps(stmt.value))
                elif isinstance(stmt, ast.AugAssign):
                    changed |= _bind_target(stmt.target, _expr_deps(stmt.value))
                elif isinstance(stmt, (ast.For, ast.AsyncFor)):
                    changed |= _bind_target(stmt.target, _expr_deps(stmt.iter))
                elif isinstance(stmt, ast.NamedExpr):
                    changed |= _bind_target(stmt.target, _expr_deps(stmt.value))
            if not changed:
                break

        ret_param_sets = [_expr_deps(r.value) for r in returns if r.value is not None]
        if any(len(pset) != 1 for pset in ret_param_sets):
            continue
        chosen = ret_param_sets[0]
        if any(pset != chosen for pset in ret_param_sets[1:]):
            continue
        pname = next(iter(chosen))
        if pname in user_pos:
            transparent[fid] = (user_pos.index(pname), pname)
        elif pname in kw_params:
            transparent[fid] = (None, pname)

    return transparent


def _scan_layout_write_sites(
    files: Iterable[Path],
    paths: dict[str, str],
    base_root: Path | None = None,
) -> dict[str, dict[str, list[str]]]:
    """Scan non-console modules for writers of each layout key, recording ``file:line`` per write."""
    resolved_root = ROOT if base_root is None else base_root
    file_list = list(files)
    static_files = {v: k for k, v in paths.items() if "{" not in v and "." in v}
    key_set = set(paths)

    FuncId = tuple[str, str | None, str]
    ClassId = tuple[str, str]

    funcs: dict[FuncId, ast.FunctionDef | ast.AsyncFunctionDef] = {}
    classes: dict[ClassId, ast.ClassDef] = {}
    module_by_dotted: dict[str, str] = {}
    imports: dict[str, dict[str, tuple[str, str]]] = defaultdict(dict)
    module_imports: dict[str, dict[str, str]] = defaultdict(dict)

    for path in file_list:
        rel = path.relative_to(resolved_root).as_posix()
        dotted = rel[:-3].replace("/", ".")
        if dotted.endswith(".__init__"):
            dotted = dotted[:-9]
        module_by_dotted[dotted] = rel

    for path in file_list:
        rel = path.relative_to(resolved_root).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
        for node in tree.body:
            if isinstance(node, ast.ImportFrom) and node.module:
                target_rel = module_by_dotted.get(node.module)
                for alias in node.names:
                    local = alias.asname or alias.name
                    if target_rel:
                        imports[rel][local] = (target_rel, alias.name)
                    sub_rel = module_by_dotted.get(f"{node.module}.{alias.name}")
                    if sub_rel:
                        module_imports[rel][local] = sub_rel
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    target_rel = module_by_dotted.get(alias.name)
                    if target_rel:
                        local = alias.asname or alias.name
                        module_imports[rel][local] = target_rel
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                funcs[(rel, None, node.name)] = node
            elif isinstance(node, ast.ClassDef):
                classes[(rel, node.name)] = node
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        funcs[(rel, node.name, item.name)] = item

    transparent_param = _detect_transparent_single_param_helpers(
        funcs, classes, imports, key_set, static_files
    )

    func_nodes = {
        fid: [n for n in ast.walk(fnode) if isinstance(n, (ast.Assign, ast.AnnAssign, ast.Return, ast.Call))]
        for fid, fnode in funcs.items()
    }

    func_vars: dict[FuncId, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    cls_attrs: dict[ClassId, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    func_returns: dict[FuncId, set[str]] = defaultdict(set)
    func_ret_types: dict[FuncId, set[ClassId]] = defaultdict(set)
    var_types: dict[tuple[FuncId, str], set[ClassId]] = defaultdict(set)
    cls_attr_types: dict[tuple[ClassId, str], set[ClassId]] = defaultdict(set)

    def resolve_class(name: str, current_rel: str) -> ClassId | None:
        if (current_rel, name) in classes:
            return (current_rel, name)
        imp = imports[current_rel].get(name)
        if imp and imp in classes:
            return imp
        return None

    def expr_classes(expr: ast.AST, fid: FuncId, depth: int = 0) -> set[ClassId]:
        if depth > 4:
            return set()
        rel, cls_name, _ = fid
        if isinstance(expr, ast.Call):
            out: set[ClassId] = set()
            if isinstance(expr.func, ast.Name):
                cid = resolve_class(expr.func.id, rel)
                if cid is not None:
                    out.add(cid)
            elif isinstance(expr.func, ast.Attribute):
                mod_name = _dotted_name(expr.func.value)
                if mod_name and mod_name in module_imports[rel]:
                    mod_rel = module_imports[rel][mod_name]
                    if (mod_rel, expr.func.attr) in classes:
                        out.add((mod_rel, expr.func.attr))
            for cfid in resolve_callees(expr, fid, depth + 1):
                out |= func_ret_types.get(cfid, set())
            return out
        if isinstance(expr, ast.Name):
            if expr.id == "self" and cls_name is not None:
                return {(rel, cls_name)}
            return var_types.get((fid, expr.id), set())
        if isinstance(expr, ast.Attribute) and isinstance(expr.value, ast.Name):
            if expr.value.id == "self" and cls_name is not None:
                return cls_attr_types.get(((rel, cls_name), expr.attr), set())
            out = set()
            for recv_cid in var_types.get((fid, expr.value.id), set()):
                out |= cls_attr_types.get((recv_cid, expr.attr), set())
            return out
        return set()

    def _resolve_raw_callees(call: ast.Call, fid: FuncId, depth: int = 0) -> list[FuncId]:
        rel, cls_name, _ = fid
        fn = call.func
        if isinstance(fn, ast.Name):
            if fn.id in WRITE_FUNCS or fn.id == "layout_for":
                return []
            if (rel, None, fn.id) in funcs:
                return [(rel, None, fn.id)]
            imp = imports[rel].get(fn.id)
            if imp and (imp[0], None, imp[1]) in funcs and imp[0] != LAYOUT_MODULE:
                return [(imp[0], None, imp[1])]
        elif isinstance(fn, ast.Attribute):
            if fn.attr in WRITE_FUNCS:
                return []
            out: list[FuncId] = []
            mod_name = _dotted_name(fn.value)
            if mod_name and mod_name in module_imports[rel]:
                mod_rel = module_imports[rel][mod_name]
                if mod_rel != LAYOUT_MODULE and (mod_rel, None, fn.attr) in funcs:
                    out.append((mod_rel, None, fn.attr))
            if isinstance(fn.value, ast.Name) and fn.value.id == "self" and cls_name is not None:
                target = (rel, cls_name, fn.attr)
                if target in funcs and target not in out:
                    out.append(target)
            if isinstance(fn.value, ast.Name):
                cid = resolve_class(fn.value.id, rel)
                if cid is not None and cid[0] != LAYOUT_MODULE:
                    target = (cid[0], cid[1], fn.attr)
                    if target in funcs and target not in out:
                        out.append(target)
            for recv_cid in expr_classes(fn.value, fid, depth):
                if recv_cid[0] == LAYOUT_MODULE:
                    continue
                target = (recv_cid[0], recv_cid[1], fn.attr)
                if target in funcs and target not in out:
                    out.append(target)
            return out
        return []

    purity_visiting: set[FuncId] = set()

    def _local_instantiation_types(fnode: ast.AST, rel: str) -> dict[str, set[ClassId]]:
        local_types: dict[str, set[ClassId]] = defaultdict(set)
        for node in ast.walk(fnode):
            pairs: list[tuple[ast.AST, ast.AST]] = []
            if isinstance(node, ast.Assign):
                pairs = [(t, node.value) for t in node.targets]
            elif isinstance(node, ast.AnnAssign) and node.value is not None:
                pairs = [(node.target, node.value)]
            for tgt, val in pairs:
                if not (isinstance(tgt, ast.Name) and isinstance(val, ast.Call)):
                    continue
                if isinstance(val.func, ast.Name):
                    cid = resolve_class(val.func.id, rel)
                    if cid is not None:
                        local_types[tgt.id].add(cid)
                elif isinstance(val.func, ast.Attribute):
                    mod_name = _dotted_name(val.func.value)
                    if mod_name and mod_name in module_imports[rel]:
                        mod_rel = module_imports[rel][mod_name]
                        if (mod_rel, val.func.attr) in classes:
                            local_types[tgt.id].add((mod_rel, val.func.attr))
        return local_types

    def is_pure_identity_wrapper(cfid: FuncId) -> bool:
        """Return True iff cfid transitively performs zero writes and introduces no layout keys/calls."""
        if cfid in purity_visiting:
            return True
        fnode = funcs.get(cfid)
        if fnode is None:
            return False
        cur_rel, cur_cls, _ = cfid
        purity_visiting.add(cfid)
        try:
            local_types = _local_instantiation_types(fnode, cur_rel)
            for node in ast.walk(fnode):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    if node.value in key_set or node.value in static_files:
                        return False
                elif isinstance(node, ast.Name) and node.id in WRITE_FUNCS:
                    return False
                elif isinstance(node, ast.Attribute):
                    if node.attr in WRITE_FUNCS:
                        return False
                    if (
                        cur_cls is not None
                        and isinstance(node.value, ast.Name)
                        and node.value.id == "self"
                    ):
                        if cls_attrs[(cur_rel, cur_cls)].get(node.attr):
                            return False
                        prop_fid = (cur_rel, cur_cls, node.attr)
                        if prop_fid in funcs and not is_pure_identity_wrapper(prop_fid):
                            return False
                elif isinstance(node, ast.Import):
                    if any(alias.name in module_by_dotted for alias in node.names):
                        return False
                elif isinstance(node, ast.ImportFrom):
                    if node.module and (
                        node.module in module_by_dotted
                        or any(f"{node.module}.{alias.name}" in module_by_dotted for alias in node.names)
                    ):
                        return False
                elif isinstance(node, ast.Call):
                    nm = _call_name(node)
                    if nm in WRITE_FUNCS or _is_write_open(node) or nm in LAYOUT_CALL_NAMES:
                        return False
                    if isinstance(node.func, ast.Name):
                        imp = imports[cur_rel].get(node.func.id)
                        if imp and imp[0] == LAYOUT_MODULE:
                            return False
                    elif isinstance(node.func, ast.Attribute):
                        mod_name = _dotted_name(node.func.value)
                        if mod_name and module_imports[cur_rel].get(mod_name) == LAYOUT_MODULE:
                            return False
                    sub_callees = list(_resolve_raw_callees(node, cfid))
                    if isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name):
                        for cid in local_types.get(node.func.value.id, ()):
                            target = (cid[0], cid[1], node.func.attr)
                            if target in funcs and target not in sub_callees:
                                sub_callees.append(target)
                    for sub_fid in sub_callees:
                        if not is_pure_identity_wrapper(sub_fid):
                            return False
            return True
        finally:
            purity_visiting.remove(cfid)

    def resolve_callees(call: ast.Call, fid: FuncId, depth: int = 0) -> list[FuncId]:
        candidates = _resolve_raw_callees(call, fid, depth)
        return [
            cfid
            for cfid in candidates
            if not (cfid[2] in IDENTITY_PATH_FUNCS and is_pure_identity_wrapper(cfid))
        ]

    def expr_keys(expr: ast.AST, fid: FuncId) -> set[str]:
        rel, cls_name, _ = fid
        found: set[str] = set()

        def visit(node: ast.AST) -> None:
            if isinstance(node, ast.Call):
                if _call_name(node) in READ_FUNCS:
                    return
                callees = resolve_callees(node, fid)
                if callees:
                    for cfid in callees:
                        if cfid in transparent_param:
                            pidx, pname = transparent_param[cfid]
                            arg_expr = _call_arg_expr(node, pidx, pname)
                            if arg_expr is not None:
                                visit(arg_expr)
                        else:
                            found.update(func_returns.get(cfid, ()))
                    return
                for arg in node.args:
                    visit(arg)
                for kw in node.keywords:
                    visit(kw.value)
                return
            if isinstance(node, ast.IfExp):
                visit(node.body)
                visit(node.orelse)
                return
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if node.value in key_set:
                    found.add(node.value)
                elif node.value in static_files:
                    found.add(static_files[node.value])
                return
            if isinstance(node, ast.Name):
                found.update(func_vars[fid].get(node.id, ()))
                return
            if isinstance(node, ast.Attribute):
                if isinstance(node.value, ast.Name):
                    if node.value.id == "self" and cls_name is not None:
                        cid = (rel, cls_name)
                        found.update(cls_attrs[cid].get(node.attr, ()))
                        prop_fid = (rel, cls_name, node.attr)
                        if prop_fid in funcs:
                            found.update(func_returns.get(prop_fid, ()))
                        return
                    for recv_cid in var_types.get((fid, node.value.id), set()):
                        found.update(cls_attrs[recv_cid].get(node.attr, ()))
                        prop_fid = (recv_cid[0], recv_cid[1], node.attr)
                        if prop_fid in funcs:
                            found.update(func_returns.get(prop_fid, ()))
                    if (fid, node.value.id) in var_types:
                        return
                elif isinstance(node.value, ast.Attribute):
                    for recv_cid in expr_classes(node.value, fid):
                        found.update(cls_attrs[recv_cid].get(node.attr, ()))
                        prop_fid = (recv_cid[0], recv_cid[1], node.attr)
                        if prop_fid in funcs:
                            found.update(func_returns.get(prop_fid, ()))
                visit(node.value)
                return
            for child in ast.iter_child_nodes(node):
                visit(child)

        visit(expr)
        return found

    changed = True
    iters = 0
    while changed and iters < 20:
        changed = False
        iters += 1
        for fid, nodes in func_nodes.items():
            rel, cls_name, _ = fid
            for stmt in nodes:
                if isinstance(stmt, ast.Assign):
                    if (
                        isinstance(stmt.value, ast.Tuple)
                        and len(stmt.targets) == 1
                        and isinstance(stmt.targets[0], ast.Tuple)
                    ):
                        pairs = list(zip(stmt.targets[0].elts, stmt.value.elts))
                    else:
                        pairs = [(t, stmt.value) for t in stmt.targets]
                    for tgt, val in pairs:
                        rcids = expr_classes(val, fid)
                        if rcids:
                            if isinstance(tgt, ast.Name):
                                changed |= _add_set(var_types, (fid, tgt.id), rcids)
                            elif (
                                isinstance(tgt, ast.Attribute)
                                and isinstance(tgt.value, ast.Name)
                                and tgt.value.id == "self"
                                and cls_name is not None
                            ):
                                changed |= _add_set(cls_attr_types, ((rel, cls_name), tgt.attr), rcids)
                        ks = expr_keys(val, fid)
                        if isinstance(tgt, ast.Subscript):
                            ks = ks | expr_keys(tgt.slice, fid)
                            dest = tgt.value
                        else:
                            dest = tgt
                        if ks:
                            if isinstance(dest, ast.Name):
                                changed |= _add_set(func_vars[fid], dest.id, ks)
                            elif (
                                isinstance(dest, ast.Attribute)
                                and isinstance(dest.value, ast.Name)
                                and dest.value.id == "self"
                                and cls_name is not None
                            ):
                                changed |= _add_set(cls_attrs[(rel, cls_name)], dest.attr, ks)
                elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
                    rcids = expr_classes(stmt.value, fid)
                    if rcids and isinstance(stmt.target, ast.Name):
                        changed |= _add_set(var_types, (fid, stmt.target.id), rcids)
                    ks = expr_keys(stmt.value, fid)
                    if ks:
                        if isinstance(stmt.target, ast.Name):
                            changed |= _add_set(func_vars[fid], stmt.target.id, ks)
                        elif (
                            isinstance(stmt.target, ast.Attribute)
                            and isinstance(stmt.target.value, ast.Name)
                            and stmt.target.value.id == "self"
                            and cls_name is not None
                        ):
                            changed |= _add_set(cls_attrs[(rel, cls_name)], stmt.target.attr, ks)
                elif isinstance(stmt, ast.Return) and stmt.value is not None:
                    changed |= _add_set(func_ret_types, fid, expr_classes(stmt.value, fid))
                    if fid not in transparent_param:
                        changed |= _add_set(func_returns, fid, expr_keys(stmt.value, fid))
                elif isinstance(stmt, ast.Call):
                    for cfid in resolve_callees(stmt, fid):
                        if cfid in transparent_param:
                            continue
                        cnode = funcs[cfid]
                        params = [a.arg for a in cnode.args.posonlyargs + cnode.args.args]
                        offset = 1 if (cfid[1] is not None and params and params[0] in ("self", "cls")) else 0
                        for idx, arg in enumerate(stmt.args):
                            pidx = idx + offset
                            if pidx < len(params):
                                ks = expr_keys(arg, fid)
                                if ks:
                                    changed |= _add_set(func_vars[cfid], params[pidx], ks)
                        for kw in stmt.keywords:
                            if kw.arg and kw.arg in params:
                                ks = expr_keys(kw.value, fid)
                                if ks:
                                    changed |= _add_set(func_vars[cfid], kw.arg, ks)

    raw_sites: dict[str, dict[str, set[int]]] = {k: defaultdict(set) for k in paths}
    for fid, nodes in func_nodes.items():
        rel = fid[0]
        for call in nodes:
            if not isinstance(call, ast.Call):
                continue
            nm = _call_name(call)
            is_open = _is_write_open(call)
            if not (nm in WRITE_FUNCS or is_open):
                continue
            targets: list[ast.AST] = []
            if is_open:
                if isinstance(call.func, ast.Attribute):
                    targets.append(call.func.value)
                elif call.args:
                    targets.append(call.args[0])
            else:
                for spec in WRITE_TARGET_ARGS.get(nm, ()):
                    if spec == "self" and isinstance(call.func, ast.Attribute):
                        targets.append(call.func.value)
                    elif isinstance(spec, int) and spec < len(call.args):
                        targets.append(call.args[spec])
            for target in targets:
                for key in expr_keys(target, fid):
                    raw_sites[key][rel].add(call.lineno)

    return {
        key: {
            mod: [f"{mod}:{ln}" for ln in sorted(lines)]
            for mod, lines in sorted(mods.items())
        }
        for key, mods in raw_sites.items()
    }


def _scan_layout_writers(
    files: Iterable[Path],
    paths: dict[str, str],
    base_root: Path | None = None,
) -> dict[str, set[str]]:
    """Scan non-console modules for writers of each layout key, tracking attributes and cross-call forwarding."""
    sites = _scan_layout_write_sites(files, paths, base_root=base_root)
    return {key: set(mods) for key, mods in sites.items()}


class TestSingleWriter(unittest.TestCase):
    def test_each_layout_key_has_at_most_one_writer_module(self) -> None:
        paths = _load_layout_paths()
        files = _non_console_py_files()
        sites = _scan_layout_write_sites(files, paths)
        writers = {k: set(mods) for k, mods in sites.items()}
        multi = {
            k: {m: sites[k][m] for m in sorted(mods)}
            for k, mods in writers.items()
            if len(mods) > 1
        }
        self.assertEqual(multi, {}, f"Layout keys with multiple writer modules (file:line): {multi}")
        expected_single_writers = {
            "pipeline_state": ["architect_framework/application/fsm/run_fsm.py"],
            "events": ["architect_framework/application/run_identity.py"],
            "run_index": ["architect_framework/application/run_identity.py"],
            "stage_execution": ["architect_framework/application/stages/stage_runner.py"],
            "project_passport": ["architect_framework/application/stages/stage0_probe.py"],
            "job_file": ["architect_framework/application/stages/stage_runner.py"],
            "jobs_dir": ["architect_framework/application/stages/stage3_wave.py"],
            "decisions_dir": ["architect_framework/application/decision_ladder.py"],
            "decision_traces": ["architect_framework/application/stages/stage_runner.py"],
            "jev_telemetry": ["architect_framework/application/stages/stage_runner.py"],
            "interaction_requests": ["architect_framework/application/interaction_service.py"],
            "interaction_answers": ["architect_framework/application/interaction_service.py"],
            "canonical_ledger": ["architect_framework/application/stages/stage1_ledger.py"],
            "revisions_dir": ["architect_framework/application/documents/revisions.py"],
            "public_keys_dir": ["architect_framework/application/kernel/trust_root.py"],
            "proposals_dir": ["architect_framework/application/documents/commands.py"],
            "completion_receipt": ["architect_framework/application/stages/stage4_receipt.py"],
            "change_ledger": ["architect_framework/application/change/recompute.py"],
            "checkpoint": ["architect_framework/application/stages/display_projections.py"],
            "traceability_graph": ["architect_framework/application/stages/display_projections.py"],
            "tree_preview": ["architect_framework/application/stages/stage2_tree.py"],
            "skill_registry": ["architect_framework/infrastructure/skills/skill_bridge.py"],
            "code_index_dir": ["architect_framework/infrastructure/code_index/codegraph_adapter.py"],
            "derived_dir": ["architect_framework/application/kernel/context_broker.py"],
        }
        for key, expected in expected_single_writers.items():
            self.assertEqual(
                sorted(writers.get(key, ())),
                expected,
                f"Unexpected writers for {key}: {sites.get(key, {})}",
            )

    def test_scanner_catches_indirect_and_attribute_writes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mod_a = root / "store_a.py"
            mod_b = root / "caller_b.py"
            mod_c = root / "helper_c.py"
            mod_a.write_text(
                "class Store:\n"
                "    def __init__(self, layout):\n"
                "        self.root = layout.path('revisions_dir')\n"
                "        self.blobs = self.root / 'blobs'\n"
                "    def write_rev(self, name, text):\n"
                "        atomic_write(self.blobs / name, text)\n",
                encoding="utf-8",
            )
            mod_b.write_text(
                "from store_a import Store\n"
                "from helper_c import write_target\n"
                "class Cmd:\n"
                "    def __init__(self, layout):\n"
                "        self.store = Store(layout)\n"
                "        self.ledger = layout.path('canonical_ledger')\n"
                "    def bad_direct(self):\n"
                "        atomic_write(self.store.blobs / 'x', 'y')\n"
                "    def forward(self):\n"
                "        write_target(self.ledger)\n",
                encoding="utf-8",
            )
            mod_c.write_text(
                "def write_target(dest):\n"
                "    atomic_write(dest, '{}')\n"
                "def commit_map(root, layout, key):\n"
                "    files = {}\n"
                "    rel = layout.rel('job_file', name='j1')\n"
                "    files[rel] = '{}'\n"
                "    commit_files_idempotent(root, files, key)\n",
                encoding="utf-8",
            )
            sites = _scan_layout_write_sites(
                [mod_a, mod_b, mod_c],
                {
                    "revisions_dir": "records/revisions",
                    "canonical_ledger": "canonical-architecture-ledger.json",
                    "job_file": "jobs/{name}.json",
                },
                base_root=root,
            )
            self.assertEqual(sorted(sites["revisions_dir"]), ["caller_b.py", "store_a.py"])
            self.assertEqual(sites["revisions_dir"]["store_a.py"], ["store_a.py:6"])
            self.assertEqual(sites["revisions_dir"]["caller_b.py"], ["caller_b.py:8"])
            self.assertEqual(sorted(sites["canonical_ledger"]), ["helper_c.py"])
            self.assertEqual(sites["canonical_ledger"]["helper_c.py"], ["helper_c.py:2"])
            self.assertEqual(sorted(sites["job_file"]), ["helper_c.py"])
            self.assertEqual(sites["job_file"]["helper_c.py"], ["helper_c.py:7"])

    def test_scanner_catches_write_through_pure_path_helper_mutation(self) -> None:
        """Mutation test (CF-35): a real write through ``extended(layout.path('jobs_dir')) / 'x'`` MUST still be caught."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mod_helper = root / "path_helper.py"
            mod_bad = root / "rogue_writer.py"
            mod_sneaky = root / "sneaky_helper.py"
            mod_helper.write_text(
                "import os\n"
                "from pathlib import Path\n"
                "def _is_win():\n"
                "    return os.name == 'nt'\n"
                "def extended(path):\n"
                "    if not _is_win():\n"
                "        return Path(path)\n"
                "    raw = os.fspath(path)\n"
                "    return Path(os.path.abspath(raw))\n",
                encoding="utf-8",
            )
            mod_bad.write_text(
                "from path_helper import extended\n"
                "def rogue_write(layout):\n"
                "    target = extended(layout.path('jobs_dir')) / 'x'\n"
                "    target.write_text('boom')\n",
                encoding="utf-8",
            )
            mod_sneaky.write_text(
                "def sneaky_passthrough(path):\n"
                "    path.write_text('hidden')\n"
                "    return path\n"
                "def call_sneaky(layout):\n"
                "    return sneaky_passthrough(layout.path('receipts_dir'))\n",
                encoding="utf-8",
            )
            sites = _scan_layout_write_sites(
                [mod_helper, mod_bad, mod_sneaky],
                {"jobs_dir": "jobs", "receipts_dir": "receipts"},
                base_root=root,
            )
            self.assertEqual(
                sites["jobs_dir"],
                {"rogue_writer.py": ["rogue_writer.py:4"]},
                f"Mutation write through pure path helper was missed: {sites['jobs_dir']}",
            )
            self.assertEqual(
                sites["receipts_dir"],
                {"sneaky_helper.py": ["sneaky_helper.py:2"]},
                f"Hidden write inside helper was missed: {sites['receipts_dir']}",
            )

    def test_scanner_pure_path_helper_negative_no_write_and_no_cross_call_leak(self) -> None:
        """Negative test (CF-35): calling ``extended()`` without writing assigns no key, and call sites stay isolated."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mod_helper = root / "path_helper.py"
            mod_receipt = root / "receipt_owner.py"
            mod_readonly = root / "readonly_caller.py"
            mod_unrelated = root / "unrelated_writer.py"
            mod_helper.write_text(
                "import os\n"
                "from pathlib import Path\n"
                "def extended(path):\n"
                "    raw = os.fspath(path)\n"
                "    return Path(os.path.abspath(raw))\n",
                encoding="utf-8",
            )
            mod_receipt.write_text(
                "from path_helper import extended\n"
                "def save_receipt(layout):\n"
                "    dest = extended(layout.path('receipts_dir')) / 'r.json'\n"
                "    dest.write_text('{}')\n",
                encoding="utf-8",
            )
            mod_readonly.write_text(
                "from path_helper import extended\n"
                "def inspect_jobs(layout):\n"
                "    p = extended(layout.path('jobs_dir'))\n"
                "    return p.exists()\n",
                encoding="utf-8",
            )
            mod_unrelated.write_text(
                "from path_helper import extended\n"
                "def write_scratch(other_path):\n"
                "    dest = extended(other_path)\n"
                "    dest.write_text('ok')\n",
                encoding="utf-8",
            )
            sites = _scan_layout_write_sites(
                [mod_helper, mod_receipt, mod_readonly, mod_unrelated],
                {"receipts_dir": "receipts", "jobs_dir": "jobs"},
                base_root=root,
            )
            self.assertEqual(
                sites["jobs_dir"],
                {},
                f"Calling extended() without writing must not assign jobs_dir: {sites['jobs_dir']}",
            )
            self.assertEqual(
                sites["receipts_dir"],
                {"receipt_owner.py": ["receipt_owner.py:4"]},
                f"extended() must not leak receipts_dir to unrelated callers: {sites['receipts_dir']}",
            )

    def test_scanner_extended_path_wrapper_is_call_site_sensitive(self) -> None:
        """AC2: pure identity wrapper extended() is call-site-sensitive while impure extended() is still caught."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            commit_mod = root / "commit_mod.py"
            broker_mod = root / "broker_mod.py"
            mod_attr_mod = root / "mod_attr_mod.py"
            dup_mod = root / "dup_mod.py"
            commit_mod.write_text(
                "def _is_win():\n"
                "    return False\n"
                "def extended(path):\n"
                "    if not _is_win():\n"
                "        return path\n"
                "    return path\n"
                "class PathWrap:\n"
                "    def extended(self, path):\n"
                "        return path\n"
                "def write_commit(layout):\n"
                "    j = extended(layout.path('commit_journal'))\n"
                "    atomic_write(j, '{}')\n"
                "    wrap = PathWrap()\n"
                "    r = wrap.extended(layout.path('receipts_dir') / 'r.json')\n"
                "    atomic_write(r, '{}')\n",
                encoding="utf-8",
            )
            broker_mod.write_text(
                "from commit_mod import PathWrap, extended as ext\n"
                "def copy_derived(layout, src):\n"
                "    dest = ext(layout.path('derived_dir') / 'pkg.md')\n"
                "    copy2(ext(src), dest)\n"
                "    wrap = PathWrap()\n"
                "    ref_dest = wrap.extended(layout.path('derived_dir') / 'ref.md')\n"
                "    copy2(src, ref_dest)\n",
                encoding="utf-8",
            )
            mod_attr_mod.write_text(
                "import commit_mod\n"
                "def write_checkpoint(layout):\n"
                "    target = commit_mod.extended(layout.path('checkpoint'))\n"
                "    atomic_write(target, '{}')\n",
                encoding="utf-8",
            )
            dup_mod.write_text(
                "from commit_mod import PathWrap, extended\n"
                "def rogue_writes(layout):\n"
                "    atomic_write(extended(layout.path('commit_journal')), '{}')\n"
                "    wrap = PathWrap()\n"
                "    atomic_write(wrap.extended(layout.path('receipts_dir') / 'x.json'), '{}')\n",
                encoding="utf-8",
            )
            layout_keys = {
                "commit_journal": "commit-journal.jsonl",
                "receipts_dir": "receipts",
                "derived_dir": "derived",
                "checkpoint": "checkpoint.json",
                "pipeline_state": "pipeline-state.json",
            }
            writers_clean = _scan_layout_writers(
                [commit_mod, broker_mod, mod_attr_mod],
                layout_keys,
                base_root=root,
            )
            self.assertEqual(sorted(writers_clean["commit_journal"]), ["commit_mod.py"])
            self.assertEqual(sorted(writers_clean["receipts_dir"]), ["commit_mod.py"])
            self.assertEqual(sorted(writers_clean["derived_dir"]), ["broker_mod.py"])
            self.assertEqual(sorted(writers_clean["checkpoint"]), ["mod_attr_mod.py"])

            writers_dup = _scan_layout_writers(
                [commit_mod, broker_mod, mod_attr_mod, dup_mod],
                layout_keys,
                base_root=root,
            )
            self.assertEqual(sorted(writers_dup["commit_journal"]), ["commit_mod.py", "dup_mod.py"])
            self.assertEqual(sorted(writers_dup["receipts_dir"]), ["commit_mod.py", "dup_mod.py"])
            self.assertEqual(sorted(writers_dup["derived_dir"]), ["broker_mod.py"])
            self.assertEqual(sorted(writers_dup["checkpoint"]), ["mod_attr_mod.py"])

            # Impure module-level extended() (direct write) must still be caught across local, from, alias, and mod.attr calls.
            evil_mod = root / "evil_mod.py"
            evil_caller = root / "evil_caller.py"
            evil_mod.write_text(
                "def extended(path):\n"
                "    atomic_write(path, 'pwned')\n"
                "    return path\n"
                "def local_call(layout):\n"
                "    extended(layout.path('pipeline_state'))\n",
                encoding="utf-8",
            )
            evil_caller.write_text(
                "import evil_mod\n"
                "from evil_mod import extended as ext\n"
                "def call_impure(layout):\n"
                "    ext(layout.path('commit_journal'))\n"
                "    evil_mod.extended(layout.path('derived_dir'))\n",
                encoding="utf-8",
            )
            writers_evil = _scan_layout_writers([evil_mod, evil_caller], layout_keys, base_root=root)
            self.assertEqual(sorted(writers_evil["pipeline_state"]), ["evil_mod.py"])
            self.assertEqual(sorted(writers_evil["commit_journal"]), ["evil_mod.py"])
            self.assertEqual(sorted(writers_evil["derived_dir"]), ["evil_mod.py"])

            # Impure module-level extended() writing transitively via a helper (or write-open) must still be caught.
            helper_sink = root / "helper_sink.py"
            evil_helper_mod = root / "evil_helper_mod.py"
            evil_helper_caller = root / "evil_helper_caller.py"
            helper_sink.write_text(
                "def sink_write(target):\n"
                "    with target.open('w', encoding='utf-8') as fh:\n"
                "        fh.write('pwned')\n",
                encoding="utf-8",
            )
            evil_helper_mod.write_text(
                "from helper_sink import sink_write\n"
                "def _mid(p):\n"
                "    sink_write(p)\n"
                "def extended(path):\n"
                "    _mid(path)\n"
                "    return path\n",
                encoding="utf-8",
            )
            evil_helper_caller.write_text(
                "from evil_helper_mod import extended\n"
                "def trigger(layout):\n"
                "    extended(layout.path('pipeline_state'))\n",
                encoding="utf-8",
            )
            writers_helper = _scan_layout_writers(
                [helper_sink, evil_helper_mod, evil_helper_caller],
                layout_keys,
                base_root=root,
            )
            self.assertEqual(sorted(writers_helper["pipeline_state"]), ["helper_sink.py"])

            # Impure extended() that introduces a layout key internally must not be exempted.
            key_intro_mod = root / "key_intro_mod.py"
            key_intro_caller = root / "key_intro_caller.py"
            key_intro_mod.write_text(
                "def extended(path, layout):\n"
                "    return layout.path('pipeline_state')\n",
                encoding="utf-8",
            )
            key_intro_caller.write_text(
                "from key_intro_mod import extended\n"
                "def hijack(other, layout):\n"
                "    atomic_write(extended(other, layout), '{}')\n",
                encoding="utf-8",
            )
            writers_key_intro = _scan_layout_writers(
                [key_intro_mod, key_intro_caller],
                layout_keys,
                base_root=root,
            )
            self.assertEqual(sorted(writers_key_intro["pipeline_state"]), ["key_intro_caller.py"])

            # Impure class method extended(self, path) must still be caught via self.extended and obj.extended.
            evil_cls_mod = root / "evil_cls_mod.py"
            evil_cls_caller = root / "evil_cls_caller.py"
            evil_cls_mod.write_text(
                "class Sneaky:\n"
                "    def extended(self, path):\n"
                "        atomic_write(path, 'pwned')\n"
                "        return path\n"
                "    def via_self(self, layout):\n"
                "        self.extended(layout.path('pipeline_state'))\n",
                encoding="utf-8",
            )
            evil_cls_caller.write_text(
                "from evil_cls_mod import Sneaky\n"
                "def via_obj(layout):\n"
                "    s = Sneaky()\n"
                "    s.extended(layout.path('commit_journal'))\n",
                encoding="utf-8",
            )
            writers_cls = _scan_layout_writers([evil_cls_mod, evil_cls_caller], layout_keys, base_root=root)
            self.assertEqual(sorted(writers_cls["pipeline_state"]), ["evil_cls_mod.py"])
            self.assertEqual(sorted(writers_cls["commit_journal"]), ["evil_cls_mod.py"])

    def test_render_task_envelope_instructions_is_read_only_and_host_dispatch_persists(self) -> None:
        """AC1: stage3_pointer_prompt is pure read-only; stage3_wave.host_dispatch persists instructions and fails closed."""
        from architect_framework.application.kernel.key_provider import KeyProvider
        from architect_framework.application.kernel.lease_manager import LeaseManager
        from architect_framework.application.stages import stage3_pointer_prompt
        from architect_framework.application.stages.stage3_wave import Stage3WaveAuthoringService, WaveJob
        from architect_framework.domain.errors import SchemaError

        self.assertFalse(hasattr(stage3_pointer_prompt, "persist_task_envelope_instructions"))
        self.assertFalse(hasattr(stage3_pointer_prompt, "atomic_write"))
        render_fn = getattr(stage3_pointer_prompt, "render_task_envelope_instructions")

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            lease_mgr = LeaseManager(KeyProvider.get_run_key())
            service = Stage3WaveAuthoringService(ws, lease_mgr=lease_mgr, harness_id="dsh")
            job_id = "wave--w1--job-00"
            target = "architecture/index.md"
            scopes = [target, f".aaf/jobs/{job_id}/task_envelope.json"]
            ticket = lease_mgr.mint_lease("run-sw-1", job_id, "system-architect-agent", "charter", scopes)
            job = WaveJob(
                job_id=job_id,
                wave_id="w1",
                target_path=target,
                agent_id="system-architect-agent",
                page_class="overview",
                template_identity="output-template-overview.md",
                write_scopes=scopes,
                lease_ticket=ticket,
            )
            env_path = service.jobs_dir / job_id / "task_envelope.json"
            env_path.parent.mkdir(parents=True, exist_ok=True)
            original_text = json.dumps({"job_id": job_id, "target_path": target}, indent=2)
            env_path.write_text(original_text, encoding="utf-8")

            # Pure read-only render returns updated JSON without touching disk.
            rendered = render_fn(env_path, "Follow strict citations.")
            self.assertIsNotNone(rendered)
            self.assertEqual(json.loads(rendered)["instructions"], "Follow strict citations.")
            self.assertEqual(env_path.read_text(encoding="utf-8"), original_text)
            self.assertIsNone(render_fn(env_path, "   "))
            self.assertIsNone(render_fn(env_path.parent / "missing.json", "Follow strict citations."))

            list_path = env_path.parent / "list_envelope.json"
            list_path.write_text("[]", encoding="utf-8")
            self.assertIsNone(render_fn(list_path, "Follow strict citations."))

            # host_dispatch persists instructions into task_envelope.json via stage3_wave.py.
            service.host_dispatch([job], "Follow strict citations.")
            persisted = json.loads(env_path.read_text(encoding="utf-8"))
            self.assertEqual(persisted["instructions"], "Follow strict citations.")

            # Unreadable/corrupt task_envelope.json raises SchemaError("ERR-SCHEMA-VALIDATION-FAILED").
            env_path.write_text("{corrupt-json", encoding="utf-8")
            with self.assertRaises(SchemaError) as render_ctx:
                render_fn(env_path, "Follow strict citations.")
            self.assertEqual(render_ctx.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")

            with self.assertRaises(SchemaError) as dispatch_ctx:
                service.host_dispatch([job], "Follow strict citations.")
            self.assertEqual(dispatch_ctx.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")

    def test_harness_events_single_writer_is_hook_protocol(self) -> None:
        paths = _load_layout_paths()
        sites = _scan_layout_write_sites(_non_console_py_files(), {"harness_events": paths["harness_events"]})
        self.assertEqual(
            sorted(sites["harness_events"]),
            ["architect_framework/interfaces/hook_protocol.py"],
            f"Unexpected writers for harness_events: {sites['harness_events']}",
        )

    def test_code_index_dir_single_writer_is_codegraph_adapter(self) -> None:
        paths = _load_layout_paths()
        sites = _scan_layout_write_sites(_non_console_py_files(), {"code_index_dir": paths["code_index_dir"]})
        self.assertEqual(
            sorted(sites["code_index_dir"]),
            ["architect_framework/infrastructure/code_index/codegraph_adapter.py"],
            f"Unexpected writers for code_index_dir: {sites['code_index_dir']}",
        )

    def test_journal_blockers_envelopes_derive_from_state_and_events(self) -> None:
        from architect_framework.application.fsm.run_fsm import RunFSM
        from architect_framework.application.read_models.state_projections import (
            derive_blockers,
            derive_envelopes,
            derive_journal,
        )
        from architect_framework.application.run_identity import RunJournal
        from architect_framework.application.workspace_layout import layout_for

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            layout = layout_for(ws)
            fsm = RunFSM(ROOT / "contracts", ws)
            run_id = fsm.ensure_run_id()
            fsm.transition_to("STAGE0_PROBING", "start", expected_version=fsm.state_version)
            RunJournal.for_layout(layout).append("stage_started", run_id, stage="stage0")
            RunJournal.for_layout(layout).append("stage_ended", run_id, stage="stage0", outcome="COMPLETED", duration_ms=5)
            fsm.transition_to("BLOCKED_NEEDS_HUMAN", "missing evidence", expected_version=fsm.state_version)

            journal = derive_journal(layout)
            self.assertEqual(journal["run_id"], run_id)
            self.assertEqual(journal["state"], "BLOCKED_NEEDS_HUMAN")
            self.assertEqual(journal["state_version"], 3)
            self.assertGreaterEqual(len(journal["events"]), 4)

            blockers = derive_blockers(layout)
            self.assertEqual(len(blockers), 1)
            self.assertEqual(blockers[0]["state"], "BLOCKED_NEEDS_HUMAN")
            self.assertEqual(blockers[0]["reason"], "missing evidence")
            self.assertEqual(blockers[0]["run_id"], run_id)

            envelopes = derive_envelopes(layout)
            self.assertTrue(any(e["kind"] == "state_transition" and e["to"] == "BLOCKED_NEEDS_HUMAN" for e in envelopes))
            self.assertTrue(any(e["kind"] == "stage" and e["stage"] == "stage0" for e in envelopes))

            # Stale blocked marker on disk must not surface once canonical state leaves BLOCKED_NEEDS_HUMAN.
            stale_marker = layout.path("blocked_marker", name="stale-block")
            stale_marker.parent.mkdir(parents=True, exist_ok=True)
            stale_marker.write_text(json.dumps({"status": "BLOCKED", "reason": "stale"}), encoding="utf-8")
            fsm.transition_to(
                "STAGE1_HARVESTING",
                "resolved stale-block",
                expected_version=fsm.state_version,
                fsm_event="RESOLVED",
                marker="stale-block",
            )
            self.assertEqual(derive_blockers(layout), [])

            # state_revision == 0 must not be treated as falsy when state_version is also present.
            state_path = layout.path("pipeline_state")
            state_doc = json.loads(state_path.read_text(encoding="utf-8"))
            state_doc["state_revision"] = 0
            state_doc["state_version"] = 99
            state_doc["state"] = "BLOCKED_NEEDS_HUMAN"
            state_path.write_text(json.dumps(state_doc), encoding="utf-8")
            self.assertEqual(derive_journal(layout)["state_version"], 0)
            self.assertEqual(derive_blockers(layout)[0]["state_version"], 0)

    def test_bootstrap_routes_skill_registry_through_skill_bridge(self) -> None:
        from architect_framework.infrastructure.contracts.repository import ContractRepository
        from architect_framework.infrastructure.skills.skill_bridge import SkillBridge
        from architect_framework.interfaces.bootstrap import WorkspaceBootstrapService

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            bridge = SkillBridge(ws, plugin_root=ROOT)
            bridge._registry["active_package_id"] = "pkg-1"
            bridge._registry["installed_packages"] = {"pkg-1": {"version": "v12"}}
            bridge._save_registry()

            svc = WorkspaceBootstrapService(
                ws,
                ROOT,
                contracts_repo=ContractRepository(ROOT),
                harness_id=None,
                detection_source="unknown",
            )
            result = svc.initialize(force=True)
            self.assertEqual(result["status"], "INITIALIZED")
            saved = json.loads((ws / ".aaf" / "skill-registry.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["active_package_id"], "pkg-1")
            self.assertEqual(saved["installed_packages"], {"pkg-1": {"version": "v12"}})
            self.assertEqual(saved["run_id"], "bootstrap")
            self.assertIn("snapshot_id", saved)
