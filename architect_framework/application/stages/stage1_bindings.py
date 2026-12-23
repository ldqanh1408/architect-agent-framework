"""The framework model engine (P06-66, SPEC_25 S25.62): CodeGraph bindings joined to ast-grep literal rules by line span.

For each file and each model of its syntax (models are data, ``stage1_models``; nothing here branches on a framework):

1. the file must be bound: an import the code index read in that file (an ``import`` node, or a trusted ``imports``
   edge), its path, a superclass (the line span of the class that extends it), a global function it calls or a C#
   implicit type it names. An unbound file yields nothing, whatever the text looks like;
2. the model's ast-grep ``Config`` runs over the file; a match in a region that does not parse is skipped;
3. a match whose required captures are all literals is a decided item with the model's tokens; a dynamic capture or a
   receiver the file does not bind (a ``factories`` call or a ``types`` declaration) makes an undecided item that keeps
   them as candidate tokens and says why;
4. prefixes join within the same file only (a class annotation, a receiver's factory, an enclosing block); a path that
   starts with a reset marker drops the prefixes around it;
5. ``augment`` / ``augment_remove`` models add or remove tokens on the endpoints of the same file they enclose, lie in
   or share a receiver with;
6. ``apply_framework_items`` puts the model items in place of the generic structure item of the same
   ``(file, line_start, declaration name)``; duplicates are dropped.

Nothing is inflected: values keep the spelling and case of the source.
"""

from __future__ import annotations

import itertools
import re
from dataclasses import dataclass, replace
from fnmatch import fnmatchcase
from pathlib import PurePosixPath
from typing import Any, Iterable, Sequence
from urllib.parse import urljoin

from architect_framework.application import ports as app_ports
from architect_framework.application.ports import CodeIndexResult, CodeNode, CodeRef, code_index_path

from . import stage1_astgrep as astgrep
from .stage1_code_index import CodeIndexParser, extract_embedded_script, guarded_ast, trusted_edges
from .stage1_models import AUGMENT_TARGET_KIND, FrameworkModel, file_route
from .stage1_parsers_base import ParsedItem, Stage1Parser, make_item

_WHOLE_FILE = (1, 1 << 30)
_BOUNDARIES = (".", "/", "\\", ":")
_EXTENDS = frozenset({"extends", "implements", "inherits"})
_SCOPES = frozenset({"class", "interface", "struct", "component"})
_SYMBOLS = frozenset({"class", "interface", "type_alias", "struct", "enum", "function", "method", "component"})
_SUBSTITUTION = ("interpolat", "substitution", "variable", "embedded")
_LISTS = frozenset(
    {"array", "list", "array_literal", "collection_literal", "array_initializer", "element_value_array_initializer"}
)
_BOOLS = frozenset({"true", "false", "boolean", "boolean_literal"})
_NUMBERS = ("integer", "float", "number", "decimal")
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")  # an absolute client URL names its scheme
_IDENTIFIER = re.compile(r"^[A-Za-z_$][\w$]*$")
_JS_SYNTAX = frozenset({"javascript", "typescript", "tsx"})
_HTML_SUFFIXES = frozenset(
    {".html", ".htm", ".erb", ".ejs", ".j2", ".jinja", ".jinja2", ".twig", ".hbs", ".handlebars", ".mustache"}
)
_HCL_SUFFIXES = frozenset({".tf", ".hcl", ".tfvars"})
_UNINDEXED_SUFFIXES = _HTML_SUFFIXES | _HCL_SUFFIXES
_SFC_SUFFIXES = frozenset({".vue", ".svelte", ".astro"})
_TEMPLATE_EXPR = re.compile(r"\{\{|\{%|<%|@[A-Za-z_(]")
Value = str | tuple[str, ...]


def _suffix(file: str) -> str:
    return PurePosixPath(file.replace("\\", "/")).suffix.lower()


def _syntaxes_for_path(file: str) -> frozenset[str]:
    ext = _suffix(file)
    if ext in _HTML_SUFFIXES:
        return frozenset({"html"})
    if ext in _SFC_SUFFIXES:
        return frozenset({"html", "javascript", "typescript", "tsx"})
    syntax = astgrep.syntax_for_path(file)
    return frozenset({syntax}) if syntax else frozenset()


@dataclass(frozen=True)
class ModelItem:
    """An item a model produced, with the declaration it replaces (empty when it names none)."""

    model_id: str
    item: ParsedItem
    declaration: str = ""


@dataclass(frozen=True)
class _Facts:
    imports: frozenset[str]
    refs: tuple[CodeRef, ...]
    symbols: tuple[CodeNode, ...]
    extends: tuple[tuple[str, CodeNode], ...]  # (superclass name, class node) from trusted edges


@dataclass
class _Record:
    framework: str
    model_id: str
    item: ParsedItem
    declaration: str
    receiver: str
    start: int
    end: int


def _facts(result: CodeIndexResult, path: str) -> _Facts:
    in_file = {n.id: n for n in result.nodes if n.file_path == path}
    by_id = {n.id: n for n in result.nodes}
    imports = {n.name for n in in_file.values() if n.kind == "import" and n.name}
    extends: list[tuple[str, CodeNode]] = []
    for edge in trusted_edges(result):
        source, target = in_file.get(edge.source), by_id.get(edge.target)
        if source is None:
            continue
        if edge.kind == "imports":
            imports.add(target.qualified_name if target is not None else edge.target)
        elif edge.kind in _EXTENDS and target is not None:
            extends.append((target.name, source))
    return _Facts(
        imports=frozenset(imports),
        refs=tuple(r for r in result.unresolved_refs if r.file_path == path),
        symbols=tuple(n for n in in_file.values() if n.kind in _SYMBOLS),
        extends=tuple(extends),
    )


def _import_matches(name: str, wanted: str) -> bool:
    return name == wanted or (name.startswith(wanted) and name[len(wanted)] in _BOUNDARIES)


def _bound_spans(model: FrameworkModel, facts: _Facts, path: str) -> list[tuple[int, int]]:
    """Line spans of ``path`` the model is bound in: the whole file, the classes that extend a superclass, or none."""
    b = model.binding
    if any(_import_matches(i, w) for i in facts.imports for w in b.imports):
        return [_WHOLE_FILE]
    if any(fnmatchcase(path, g) for g in b.path_globs):
        return [_WHOLE_FILE]
    if any(r.reference_kind == "calls" and r.reference_name in b.global_functions for r in facts.refs):
        return [_WHOLE_FILE]
    if any(r.reference_name == t or r.reference_name.startswith(t + ".") for r in facts.refs for t in b.implicit_types):
        return [_WHOLE_FILE]
    spans: list[tuple[int, int]] = []
    for ref in facts.refs:
        if ref.reference_kind in _EXTENDS and ref.reference_name in b.superclasses:
            scopes = [s for s in facts.symbols if s.kind in _SCOPES and s.start_line <= ref.line <= s.end_line]
            if scopes:
                inner = min(scopes, key=lambda s: s.end_line - s.start_line)
                spans.append((inner.start_line, inner.end_line))
    spans.extend((node.start_line, node.end_line) for name, node in facts.extends if name in b.superclasses)
    return spans


def _strip_quotes(text: str) -> str:
    body = text.lstrip("rRbBuUfF@$")
    for quote in ('"""', "'''", '"', "'", "`"):
        if body.startswith(quote) and body.endswith(quote) and len(body) >= 2 * len(quote):
            return body[len(quote) : len(body) - len(quote)]
    return body


def _is_substitution(kind: str) -> bool:
    return any(s in kind for s in _SUBSTITUTION)


def _string(node: Any, template: bool) -> str | None:
    named = [c for c in node.children() if c.is_named() and not c.kind().endswith(("_start", "_end"))]
    if not named:
        return _strip_quotes(node.text())
    parts: list[str] = []
    for i, child in enumerate(named):
        if _is_substitution(child.kind()):
            if not template or i == 0:
                return None
            inner = [c for c in child.children() if c.is_named()]
            parts.append("{" + (inner[0].text() if len(inner) == 1 else child.text().strip("${}#")) + "}")
        else:
            parts.append(child.text())
    return "".join(parts)


def literal(node: Any, template: bool = False) -> Value | None:
    """The value of a literal capture, or ``None`` when it is not one (a name such as ``Paths.ORDERS`` is not).

    Literals: strings without interpolation (raw strings and text blocks included), numbers, booleans, lists of
    literals and ``+`` of literal strings. With ``template`` a template string with a literal head is one too, each
    substitution written ``{expr}``.
    """
    kind = node.kind()
    named = [c for c in node.children() if c.is_named()]
    if "string" in kind or kind in ("text_block", "heredoc_body"):
        return _string(node, template)
    if kind == "attribute_value":
        val = node.text()
        return None if _TEMPLATE_EXPR.search(val) else val
    if kind == "quoted_attribute_value":
        val = _strip_quotes(node.text())
        return None if _TEMPLATE_EXPR.search(val) else val
    if kind in _BOOLS or (any(n in kind for n in _NUMBERS) and not named):
        return node.text()
    if kind == "simple_symbol":  # a Ruby symbol ``:name`` stands for the name as written
        return node.text()[1:]
    if kind in ("parenthesized_expression", "jsx_expression") and len(named) == 1:
        return literal(named[0], template)
    if kind in _LISTS:
        values = [literal(c, template) for c in named]
        if any(not isinstance(v, str) for v in values):
            return None
        return tuple(v for v in values if isinstance(v, str))
    if "binary" in kind and len(named) == 2:
        operators = [c.text() for c in node.children() if not c.is_named()]
        left, right = literal(named[0], template), literal(named[1], template)
        if operators == ["+"] and isinstance(left, str) and isinstance(right, str):
            return left + right
    return None


def _immutable_js_url(root: Any, use: Any) -> str | None:
    """Resolve a simple JS const in a surrounding scope, before the reference."""
    name = use.text()
    declarations = [
        node for node in root.root().find_all(kind="variable_declarator")
        if node.field("name") is not None and node.field("name").text() == name
    ]
    if len(declarations) != 1:
        return None
    declaration = declarations[0]
    parent = declaration.parent()
    if (
        parent is None or parent.kind() != "lexical_declaration" or parent.child(0).kind() != "const"
        or declaration.range().end.index >= use.range().start.index
    ):
        return None
    scope = parent.parent()
    if scope is not None and scope.kind() == "export_statement":
        scope = scope.parent()
    ancestor = use.parent()
    while ancestor is not None and not (scope is not None and _same(ancestor, scope)):
        parameters = ancestor.field("parameters") or ancestor.field("parameter")
        if parameters is not None and re.search(rf"(?<![\w$]){re.escape(name)}(?![\w$])", parameters.text()):
            return None
        ancestor = ancestor.parent()
    initializer = declaration.field("value")
    if ancestor is None or initializer is None or initializer.kind() not in {"string", "template_string", "binary_expression"}:
        return None
    value = literal(initializer)
    return value if isinstance(value, str) else None


def _client_literal(root: Any, node: Any, syntax: str, template: bool) -> Value | None:
    if syntax not in _JS_SYNTAX:
        return literal(node, template)
    if node.kind() == "identifier":
        return _immutable_js_url(root, node)
    if node.kind() != "template_string" or not template:
        return literal(node, template)
    pieces: list[str] = []
    for child in node.named_children():
        if child.kind() == "template_substitution":
            inner = child.named_children()
            expression = inner[0] if len(inner) == 1 else None
            value = _immutable_js_url(root, expression) if expression is not None and expression.kind() == "identifier" else None
            if value is None and not pieces:
                return None
            pieces.append(value if value is not None else "{" + child.text()[2:-1] + "}")
        else:
            pieces.append(child.text())
    return "".join(pieces)


def _callee(node: Any) -> str | None:
    """The called name of a call node (``acme``, ``acme.router``), or ``None`` when ``node`` is not a call."""
    text = node.text()
    if "(" not in text or not text.rstrip().endswith(")"):
        return None
    callee = text.split("(", 1)[0].strip()
    return callee[4:].strip() if callee.startswith("new ") else callee


def _type_name(text: str) -> str:
    return re.sub(r"[<\[].*$", "", text.strip().lstrip(":").strip().lstrip("*&").strip()).rstrip("?*")


def _first(node: Any) -> Any:
    if node is not None and node.kind() == "expression_list":
        named = [c for c in node.children() if c.is_named()]
        return named[0] if named else node
    return node


def _binding_sites(root: Any, name: str) -> list[Any]:
    """The nodes that declare ``name``: its parent holds it (or the expression list around it) as the field ``name``,
    ``left`` or ``pattern`` (the tree-sitter field names of a declaration, an assignment and a parameter)."""
    sites: list[Any] = []
    for leaf in root.root().find_all({"rule": {"regex": "^" + re.escape(name) + "$"}}):
        if leaf.children():
            continue
        held = leaf.parent() if leaf.parent() is not None and leaf.parent().kind() == "expression_list" else leaf
        site = held.parent()
        if site is not None and any(_same(site.field(f), held) for f in ("name", "left", "pattern")):
            sites.append(site)
    return sites


def _same(a: Any, b: Any) -> bool:
    return a is not None and a.kind() == b.kind() and _range(a) == _range(b)


def _receiver_bound(root: Any, node: Any, factories: tuple[str, ...], types: tuple[str, ...]) -> bool:
    """Whether the receiver ``node`` is a factory call or a name the same file binds to a factory call or a type."""
    if _callee(node) in factories:
        return True
    name = node.text()
    if not _IDENTIFIER.match(name):
        return False
    for site in _binding_sites(root, name):
        value = _first(site.field("value") or site.field("right"))
        if value is not None and _callee(value) in factories:
            return True
        parent = site.parent()
        typ = site.field("type") or (parent.field("type") if parent is not None else None)
        if typ is not None and _type_name(typ.text()) in types:
            return True
    return False


def _within(start: int, end: int, spans: Iterable[tuple[int, int]]) -> bool:
    return any(s <= start and end <= e for s, e in spans)


def _overlaps(start: int, end: int, spans: Iterable[tuple[int, int]]) -> bool:
    return any(start <= e and s <= end for s, e in spans)


def _range(node: Any) -> tuple[int, int]:
    rng = node.range()
    return rng.start.index, rng.end.index


def _encloses(outer: tuple[int, int], inner: tuple[int, int]) -> bool:
    return outer[0] <= inner[0] and inner[1] <= outer[1]


def join_path(parts: Sequence[str], reset_markers: Sequence[str] = ()) -> str:
    """``parts`` (outermost first, own path last) joined with exactly one ``/``; a part that starts with a reset marker
    drops every part before it."""
    kept: list[str] = []
    for part in reversed(parts):
        marker = next((m for m in reset_markers if part.startswith(m)), None)
        kept.append(part if marker is None else part[len(marker) :])
        if marker is not None:
            break
    segments = [p.strip("/") for p in reversed(kept) if p.strip("/")]
    return "/" + "/".join(segments)


def _absolute_url(value: str) -> bool:
    return bool(_SCHEME.match(value)) or value.startswith("//")


def _join_client_url(parts: Sequence[str], reset_markers: Sequence[str]) -> str:
    """Join relative paths while preserving a base URL's scheme and authority."""
    url = ""
    for part in filter(None, parts):
        if not url or _absolute_url(part):
            url = part
        elif "/" in reset_markers:
            url = urljoin(url, part)
        else:
            url = url.rstrip("/") + "/" + part.lstrip("/")
    return url


@dataclass(frozen=True)
class _Prefix:
    start: int
    end: int
    value: str | None
    text: str
    receiver: str


def _prefixes(
    model: FrameworkModel, root: Any, spans: list[tuple[int, int]], regions: list[tuple[int, int]], syntax: str
) -> list[_Prefix]:
    found: list[_Prefix] = []
    if model.prefix is None:
        return found
    for config in model.prefix.rules:
        for match in astgrep.match_rules(root, dict(config)):
            start, end = astgrep.span(match)
            node = match.get_match(model.prefix.capture)
            if node is None or _overlaps(start, end, regions) or not _within(start, end, spans):
                continue
            value = _client_literal(root, node, syntax, False) if model.emit.url else literal(node)
            receiver = match.get_match(model.prefix.receiver) if model.prefix.receiver else None
            found.append(
                _Prefix(
                    *_range(match),
                    value if isinstance(value, str) else None,
                    node.text(),
                    receiver.text() if receiver else "",
                )
            )
    return found


def _declaration(model: FrameworkModel, match: Any, facts: _Facts, start: int) -> str:
    if model.emit.declaration:
        node = match.get_match(model.emit.declaration)
        return node.text() if node is not None else ""
    starting = [s for s in facts.symbols if s.start_line == start]
    return min(starting, key=lambda s: s.end_line - s.start_line).name if starting else ""


def _values(
    model: FrameworkModel, root: Any, match: Any, problems: list[str], dynamic: set[str], syntax: str
) -> dict[str, Value]:
    template = "template_path" in model.derivation
    values: dict[str, Value] = {}
    for cap in model.required:
        node = match.get_match(cap)
        if node is None:
            if cap in model.defaults:
                values[cap] = model.defaults[cap]
            else:
                problems.append(f"{cap} is absent")
                values[cap] = ""
            continue
        value = (
            _client_literal(root, node, syntax, template) if model.emit.url and cap == model.emit.path
            else literal(node, template)
        )
        if value is None:
            problems.append(f"{cap} is not a literal: {node.text()}")
            dynamic.add(cap)
            values[cap] = node.text()
        else:
            values[cap] = value
    transformed_members = set(model.emit.members).intersection(model.rule.get("transform", {}))
    for cap in {model.emit.declaration, model.emit.verb_capture, model.receiver, *model.emit.members, *model.defaults}:
        if cap and cap not in values:
            if cap in transformed_members and (member := match.get_transformed(cap)):
                values[cap] = member
                continue
            node = match.get_match(cap)
            if node is not None:
                lit = literal(node)
                values[cap] = lit if lit is not None else node.text()
            elif cap in model.defaults:
                values[cap] = model.defaults[cap]
    if model.split is not None:
        cap, sep, names = model.split
        raw = values.get(cap, "")
        parts = raw.split(sep, len(names) - 1) if isinstance(raw, str) else []
        if len(parts) != len(names):
            problems.append(f"{cap} does not split by {sep!r} into {', '.join(names)}")
            parts = [str(raw)] + [""] * (len(names) - 1)
        values.update(zip(names, parts))
    return values


def _expand(values: dict[str, Value]) -> list[dict[str, str]]:
    """One value set per combination of the list literals among ``values``."""
    keys = list(values)
    choices = [_listed(values[k]) or ("",) for k in keys]
    return [dict(zip(keys, combo)) for combo in itertools.product(*choices)]


def _listed(value: Value | None) -> tuple[str, ...]:
    if value is None:
        return ()
    return (value,) if isinstance(value, str) else value


def _items_of_match(
    model: FrameworkModel,
    file: str,
    lines: list[str],
    root: Any,
    match: Any,
    prefixes: list[_Prefix],
    facts: _Facts,
    offset: int,
    syntax: str,
) -> list[_Record]:
    start, end = astgrep.span(match)
    rng = _range(match)
    problems: list[str] = []
    dynamic: set[str] = set()
    values = _values(model, root, match, problems, dynamic, syntax)
    receiver_node = match.get_match(model.receiver) if model.receiver else None
    receiver = receiver_node.text() if receiver_node is not None else ""
    b = model.binding
    if (b.factories or b.types) and (
        receiver_node is None or not _receiver_bound(root, receiver_node, b.factories, b.types)
    ):
        problems.append(f"receiver `{receiver}` is not bound in this file to {', '.join((*b.factories, *b.types))}")
    applied = sorted(
        (
            p
            for p in prefixes
            if (p.receiver and p.receiver == receiver and (not model.emit.url or p.start <= rng[0]))
            or (not p.receiver and _encloses((p.start, p.end), rng) and (p.start, p.end) != rng)
        ),
        key=lambda p: (p.start, -p.end),
    )
    declaration = _declaration(model, match, facts, start)
    emit = model.emit
    records: list[_Record] = []
    for combo in _expand(values):
        local = list(problems)
        verb = emit.verb
        if emit.verb_capture:
            word = combo.get(emit.verb_capture, "")
            verb = model.verb_table.get(word, "") if model.verb_table else word
            if not verb:
                local.append(f"{emit.verb_capture} {word!r} is not in the verb table")
        if "file_route" in model.derivation:
            route = file_route(file, model.file_root)
            if route is None:  # the convention does not route this file (outside its root, or a private folder)
                return []
            path = route
        else:
            path = combo.get(emit.path, "") if emit.path else ""
        absolute = emit.url and _absolute_url(path) and emit.path not in dynamic
        if not absolute:
            local.extend(f"prefix is not a literal: {p.text}" for p in applied if p.value is None)
        if emit.path not in dynamic:  # a dynamic path is named as the source wrote it: nothing is derived from it
            for pattern, text in model.replacements:
                path = re.sub(pattern, text, path)
            if "path_join" in model.derivation:
                markers = model.prefix.reset_markers if model.prefix is not None else ()
                parts = [*(p.value if p.value is not None else p.text for p in applied), path]
                path = _join_client_url(parts, markers) if emit.url else join_path(parts, markers)
        tokens = emit.tokens
        if emit.url:
            absolute = _absolute_url(path)
            if local:
                if absolute:
                    tokens = emit.absolute_tokens
                elif path.startswith("/") and not path.startswith("//"):
                    tokens = emit.relative_tokens
                else:
                    tokens = tuple(dict.fromkeys((*emit.absolute_tokens, *emit.relative_tokens)))
            else:
                tokens = emit.absolute_tokens if absolute else emit.relative_tokens
        name = emit.name.format_map({**combo, "verb": verb, "path": path})
        members = tuple(m for cap in emit.members for m in _listed(values.get(cap)))
        reason = f"{model.model_id}: " + "; ".join(local) if local else ""
        item = make_item(
            file, lines, start, end, emit.kind, name, tokens=tokens, members=members, undecided=reason, offset=offset
        )
        records.append(_Record(model.framework, model.model_id, item, declaration, receiver, *rng))
    return records


def _augment(records: list[_Record], augments: list[tuple[FrameworkModel, Any]]) -> None:
    added: dict[int, list[str]] = {}
    removed: dict[int, set[str]] = {}
    for model, match in augments:
        rng = _range(match)
        node = match.get_match(model.receiver) if model.receiver else None
        receiver = node.text() if node is not None else ""
        for i, rec in enumerate(records):
            if rec.item.kind != AUGMENT_TARGET_KIND or not (
                rec.framework == model.framework
                or (model.framework == "auth" and rec.framework.startswith("web_"))
            ):
                continue
            target = (rec.start, rec.end)
            if (receiver and receiver == rec.receiver) or (
                not receiver and (_encloses(rng, target) or _encloses(target, rng))
            ):
                added.setdefault(i, []).extend(model.emit.augment)
                removed.setdefault(i, set()).update(model.emit.augment_remove)
    for i in set(added) | set(removed):
        rec = records[i]
        tokens = tuple(
            t for t in dict.fromkeys((*rec.item.tokens, *added.get(i, ()))) if t not in removed.get(i, set())
        )
        rec.item = replace(rec.item, tokens=tokens)


def _parse_passes(file: str, text: str) -> list[tuple[str, Any, list[tuple[int, int]]]]:
    ext = _suffix(file)
    if ext in _HTML_SUFFIXES:
        return [("html", astgrep.parse_source("html", text), [])]
    if ext in _SFC_SUFFIXES:
        passes: list[tuple[str, Any, list[tuple[int, int]]]] = [("html", astgrep.parse_source("html", text), [])]
        extracted = extract_embedded_script(file, text)
        if extracted is not None:
            script_syntax, script_text = extracted
            root, regions = guarded_ast(script_syntax, file, script_text)
            passes.append((script_syntax, root, regions))
        return passes
    syntax = astgrep.syntax_for_path(file)
    if not syntax:
        return []
    if syntax in _JS_SYNTAX:
        root, regions = guarded_ast(syntax, file, text)
        return [(syntax, root, regions)]
    root = astgrep.parse_source(syntax, text)
    return [(syntax, root, astgrep.error_regions(root))]


def _clamp_regions(lines: list[str], regions: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Move any error region past the last line with text onto that line, matching ``scoped_errors``."""
    last = len(lines)
    while last > 1 and not lines[last - 1].strip():
        last -= 1
    return [(min(s, last), min(max(e, min(s, last)), last)) for s, e in regions]


def framework_items(
    result: CodeIndexResult, file: str, text: str, models: Sequence[FrameworkModel], line_offset: int = 0
) -> list[ModelItem]:
    """The items ``models`` yield for ``file``; nothing for a file the index or ast-grep did not read (it is reported
    unread by the parser in front)."""
    syntaxes = _syntaxes_for_path(file)
    models = [m for m in models if m.languages & syntaxes]
    path = code_index_path(file)
    unindexed = _suffix(file) in _UNINDEXED_SUFFIXES
    if not models or path is None or (not unindexed and not result.available):
        return []
    indexed = next((f for f in result.files if f.path == path), None)
    if unindexed:
        if indexed is not None and "parse_error" in indexed.errors:
            return []
    elif indexed is None or "parse_error" in indexed.errors:
        return []
    try:
        passes = _parse_passes(file, text)
    except (RuntimeError, ValueError, TypeError):
        return []
    facts = _facts(result, path)
    lines = text.split("\n")
    records: list[_Record] = []
    augments: list[tuple[FrameworkModel, Any]] = []
    for syntax, root, raw_regions in passes:
        regions = _clamp_regions(lines, raw_regions)
        for model in models:
            if syntax not in model.languages:
                continue
            spans = _bound_spans(model, facts, path)
            if not spans:
                continue
            prefixes = _prefixes(model, root, spans, regions, syntax)
            for match in astgrep.match_rules(root, dict(model.rule)):
                start, end = astgrep.span(match)
                if _overlaps(start, end, regions) or not _within(start, end, spans):
                    continue
                if model.emit.augments:
                    augments.append((model, match))
                else:
                    records.extend(
                        _items_of_match(model, file, lines, root, match, prefixes, facts, line_offset, syntax)
                    )
    _augment(records, augments)
    seen: set[tuple[Any, ...]] = set()
    out: list[ModelItem] = []
    for rec in sorted(
        records, key=lambda r: (r.item.line_start, r.item.line_end, r.item.kind, r.item.name, r.model_id)
    ):
        key = (
            rec.item.kind,
            rec.item.name,
            rec.item.line_start,
            rec.item.line_end,
            rec.item.tokens,
            rec.item.undecided_reason,
        )
        if key not in seen:
            seen.add(key)
            out.append(ModelItem(rec.model_id, rec.item, rec.declaration))
    return out


def apply_framework_items(items: Sequence[ParsedItem], found: Sequence[ModelItem]) -> list[ParsedItem]:
    """``items`` with each generic item a model item replaces (same file, first line and declaration name) dropped and
    the model items added once."""
    if not found:
        return list(items)
    replaced = {(m.item.file, m.item.line_start, name) for m in found for name in (m.declaration, m.item.name) if name}
    kept = [i for i in items if (i.file, i.line_start, i.name) not in replaced]
    merged = list(dict.fromkeys([*kept, *(m.item for m in found)]))
    return sorted(merged, key=lambda it: (it.line_start, it.line_end, it.kind, it.name))


class FrameworkModelParser:
    """A code parser with the framework models of its syntax applied. With ``result`` (the run's code index) the
    bindings are read from it; without one the text is indexed alone through ``CodeIndexPort``."""

    def __init__(
        self, base: Stage1Parser, models: Sequence[FrameworkModel], result: CodeIndexResult | None = None
    ) -> None:
        self.base = base
        self.models = tuple(models)
        self.result = result

    def parse(self, file: str, text: str, line_offset: int = 0) -> list[ParsedItem]:
        result = self.result
        if isinstance(self.base, CodeIndexParser):
            result = result if result is not None else self.base.read_index(file, text)
            items = self.base.parse_indexed(result, file, text, line_offset)
        else:
            items = self.base.parse(file, text, line_offset)
        syntaxes = _syntaxes_for_path(file)
        models = [m for m in self.models if m.languages & syntaxes]
        if not models:
            return items
        if result is None:
            if _suffix(file) in _UNINDEXED_SUFFIXES:
                result = CodeIndexResult(available=True)
            else:
                try:
                    result = app_ports.get_code_index().index_text(file, text)
                except RuntimeError:
                    return items
        return apply_framework_items(items, framework_items(result, file, text, models, line_offset))


__all__ = ["FrameworkModelParser", "ModelItem", "apply_framework_items", "framework_items", "join_path", "literal"]
