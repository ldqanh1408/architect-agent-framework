"""Stage 1 items from a code index read through ``CodeIndexPort`` (P06-64, SPEC_25 S25.60).

A code index names symbols, what they contain and what they import; it decides no meaning. So every structural symbol
is an undecided item naming its kind and language, except an enum with members, which is a closed set of states. The
index's own ``file`` node (spanning one line past the end), its ``route`` nodes (a route is decided only by a framework
model with a binding) and its relative imports are not items. A file the index reports a ``parse_error`` for is an error
item; a file the index did not read, or a read that failed, is ``unparsed`` with the reason.

The ast-grep layer (P06-65, S25.61) guards what the index read: CodeGraph recovers symbols from a partly broken file and
reports no error, so each region that does not parse is a scoped ``parse_error`` and a symbol touching one is dropped.
It also adds the members a language defines and the index leaves out: a Python ``Enum`` is a ``state_set``, a Python
``@dataclass`` (from its decorator line), a Java ``record`` and a Kotlin ``data class`` are entities, and a Go ``struct``
gets its fields but no token. Without ast-grep nothing is guarded, so the file is reported ``unparsed``.
"""

from __future__ import annotations

import ast
import json
import re
from collections import defaultdict
from typing import Any, Iterable

from architect_framework.application import ports as app_ports
from architect_framework.application.ports import CodeEdge, CodeIndexResult, CodeNode, code_index_path

from . import stage1_astgrep as astgrep
from .stage1_parsers_base import DOMAIN_ENTITY, LIFECYCLE, ParsedItem, error_item, make_item

STRUCTURAL_KINDS = frozenset({"class", "interface", "type_alias", "struct", "enum", "function", "method", "component"})
EXPORTED_SYMBOL = "exported_symbol"
MEMBER_KINDS = frozenset({"field", "property", "enum_member"})
_JS_SYNTAX = frozenset({"javascript", "typescript", "tsx"})
TRUSTED_EDGE_KINDS = frozenset({"contains", "imports"})
TRUSTED_RESOLVERS = frozenset({"import", "framework"})


class _Graph:
    """The nodes of each file and the children each node contains, built once per result."""

    def __init__(self, result: CodeIndexResult) -> None:
        self.files = {f.path: f for f in result.files}
        self.nodes: dict[str, list[CodeNode]] = defaultdict(list)
        by_id = {n.id: n for n in result.nodes}
        for node in result.nodes:
            self.nodes[node.file_path].append(node)
        self.children: dict[str, list[CodeNode]] = defaultdict(list)
        for edge in result.edges:
            if edge.kind == "contains" and edge.target in by_id:
                self.children[edge.source].append(by_id[edge.target])


def _parse_error(errors: str) -> str:
    """The index's message when its errors for a file include a ``parse_error``; empty otherwise."""
    if not errors:
        return ""
    try:
        entries = json.loads(errors)
    except ValueError:
        return errors if "parse_error" in errors else ""
    for entry in entries if isinstance(entries, list) else []:
        if isinstance(entry, dict) and entry.get("code") == "parse_error":
            return str(entry.get("message") or "parse_error")
    return ""


def _symbol(file: str, lines: list[str], node: CodeNode, members: tuple[str, ...], offset: int) -> ParsedItem:
    if node.kind == "enum" and members:
        return make_item(
            file, lines, node.start_line, node.end_line, "state_set", node.name, tokens=(LIFECYCLE,), members=members, offset=offset
        )
    reason = f"{node.language} {node.kind.replace('_', ' ')} read by CodeGraph; what it means is not decided"
    return make_item(
        file, lines, node.start_line, node.end_line, node.kind, node.name, members=members, undecided=reason, offset=offset
    )


def _sort(items: Iterable[ParsedItem]) -> list[ParsedItem]:
    return sorted(items, key=lambda it: (it.line_start, it.line_end, it.kind, it.name))


def _overlaps(item: ParsedItem, others: Iterable[ParsedItem]) -> bool:
    return any(item.line_start <= o.line_end and o.line_start <= item.line_end for o in others)


def scoped_errors(file: str, lines: list[str], regions: list[tuple[int, int]], syntax: str, offset: int = 0) -> list[ParsedItem]:
    """One ``parse_error`` per region; a region past the last line with text is moved onto that line."""
    last = len(lines)
    while last > 1 and not lines[last - 1].strip():
        last -= 1
    errors: list[ParsedItem] = []
    for start, end in regions:
        first = min(start, last)
        span = (first, min(max(end, first), last))
        reason = f"{syntax} does not parse at lines {span[0]}-{span[1]} (ast-grep)"
        item = make_item(file, lines, span[0], span[1], "parse_error", file, undecided=reason, offset=offset)
        if all((e.line_start, e.line_end) != (item.line_start, item.line_end) for e in errors):
            errors.append(item)
    return errors


def without_overlaps(items: list[ParsedItem], errors: list[ParsedItem]) -> list[ParsedItem]:
    """``items`` with every item touching an error region dropped, plus the errors; ``items`` as given without any."""
    if not errors:
        return items
    return _sort([*(i for i in items if not _overlaps(i, errors)), *errors])


def _php_inline_html(text: str) -> bool:
    """A PHP template: ast-grep reads PHP without its HTML, so text outside ``<?php ... ?>`` is not a syntax error."""
    return not text.lstrip("\ufeff \t\r\n").startswith("<?") or re.search(r"\?>\s*\S", text) is not None


# A suffix two grammars may fit: a .h header is C to the index and may be C++; a .ts file may hold JSX. Either grammar
# reading the text whole is enough.
_SECOND_GRAMMAR = {".h": "cpp", ".ts": "tsx", ".mts": "tsx", ".cts": "tsx"}
_SCRIPT_BLOCK = re.compile(r"<script\b([^>]*)>(.*?)</script>", re.IGNORECASE | re.DOTALL)
_SCRIPT_TS_LANG = re.compile(r"""\blang\s*=\s*["']tsx?["']""", re.IGNORECASE)
_ASTRO_FENCE = re.compile(r"^---[ \t]*$", re.MULTILINE)


def _blank_non_newlines(text: str) -> str:
    return re.sub(r"[^\n]", " ", text)


def extract_embedded_script(file: str, text: str) -> tuple[str, str] | None:
    """Extract embedded script/frontmatter from ``.vue``/``.svelte``/``.astro`` while preserving 1-based line numbers."""
    lower = file.lower()
    if lower.endswith((".vue", ".svelte")):
        matches = list(_SCRIPT_BLOCK.finditer(text))
        if not matches:
            return None
        parts: list[str] = []
        cursor = 0
        is_ts = False
        for m in matches:
            attrs, body = m.group(1), m.group(2)
            if _SCRIPT_TS_LANG.search(attrs):
                is_ts = True
            body_start, body_end = m.start(2), m.end(2)
            parts.append(_blank_non_newlines(text[cursor:body_start]))
            parts.append(body)
            cursor = body_end
        parts.append(_blank_non_newlines(text[cursor:]))
        extracted = "".join(parts)
        if not extracted.strip():
            return None
        return ("tsx" if is_ts else "javascript", extracted)
    if lower.endswith(".astro"):
        cleaned = text.lstrip("\ufeff")
        if _ASTRO_FENCE.match(cleaned) is None:
            return None
        fences = list(_ASTRO_FENCE.finditer(cleaned))
        if len(fences) < 2 or fences[0].start() != 0:
            return None
        body_start, body_end = fences[0].end(), fences[1].start()
        extracted = (
            _blank_non_newlines(cleaned[:body_start])
            + cleaned[body_start:body_end]
            + _blank_non_newlines(cleaned[body_end:])
        )
        if not extracted.strip():
            return None
        return ("tsx", extracted)
    return None


def guarded_ast(syntax: str, file: str, text: str) -> tuple[Any, list[tuple[int, int]]]:
    root = astgrep.parse_source(syntax, text)
    regions = astgrep.error_regions(root)
    if regions and syntax == "php" and _php_inline_html(text):
        return root, []
    second = next((g for s, g in _SECOND_GRAMMAR.items() if file.lower().endswith(s)), None)
    if regions and second is not None:
        alternate = astgrep.parse_source(second, text)
        if not astgrep.error_regions(alternate):
            return alternate, []
    return root, regions


def _child(node: Any, kind: str) -> Any:
    return next((c for c in node.children() if c.kind() == kind), None)


def _text(node: Any) -> str:
    return node.text() if node is not None else ""


def _decorator_name(text: str) -> str:
    return text.lstrip("@").split("(", 1)[0].strip().rsplit(".", 1)[-1]


def _assigned(assignment: Any) -> list[str]:
    """Names a plain (unannotated) assignment binds, chained ones (``A = B = 1``) included."""
    names: list[str] = []
    while assignment is not None and assignment.kind() == "assignment" and assignment.field("type") is None:
        left = assignment.field("left")
        if left is not None and left.kind() == "identifier":
            names.append(left.text())
        assignment = assignment.field("right")
    return names


def _python_member(cls: Any) -> tuple[Any, str, tuple[str, ...], tuple[str, ...]] | None:
    body, supers = cls.field("body"), cls.field("superclasses")
    statements = [s.child(0) for s in (body.children() if body is not None else []) if s.kind() == "expression_statement"]
    bases = [b.text() for b in (supers.named_children() if supers is not None else []) if b.kind() in ("identifier", "attribute")]
    if any(b.rsplit(".", 1)[-1].endswith("Enum") for b in bases):
        names = [n for s in statements if s is not None for n in _assigned(s) if not n.startswith("_")]
        return cls, "state_set", (LIFECYCLE,), tuple(names)
    parent = cls.parent()
    decorated = parent is not None and parent.kind() == "decorated_definition"
    is_dataclass = decorated and any(
        _decorator_name(d.text()) == "dataclass" for d in parent.children() if d.kind() == "decorator"
    )
    fields = [
        s.field("left").text()
        for s in statements
        if s is not None and s.kind() == "assignment" and s.field("type") is not None and s.field("left").kind() == "identifier"
    ]
    return (parent if decorated else cls, "entity", (DOMAIN_ENTITY,), tuple(fields)) if fields or is_dataclass else None


def _js_members(top: Any, syntax: str) -> list[tuple[Any, str, str, tuple[str, ...], tuple[str, ...]]]:
    """Read declared shapes and their member names in source order."""
    kinds = {"class_declaration": "body"}
    if syntax != "javascript":
        kinds.update(interface_declaration="body", abstract_class_declaration="body", type_alias_declaration="value")
    found = []
    for kind, field in kinds.items():
        for declaration in top.find_all(kind=kind):
            name = _text(declaration.field("name"))
            body = declaration.field(field)
            parent = declaration.parent()
            span = parent if parent is not None and parent.kind() == "export_statement" else declaration
            if kind == "type_alias_declaration" and (body is None or body.kind() != "object_type"):
                found.append((span, "type", name, (), ()))
                continue
            member_names = (
                _text(member.field("name") or member.field("property"))
                for member in body.named_children()
            ) if body is not None else ()
            found.append((span, "entity", name, (DOMAIN_ENTITY,), tuple(dict.fromkeys(n for n in member_names if n))))
    if syntax != "javascript":
        for declaration in top.find_all(kind="enum_declaration"):
            body = declaration.field("body")
            members = tuple(
                _text(child.field("name") or child)
                for child in body.named_children() if child.kind() != "comment"
            ) if body is not None else ()
            if members:
                found.append((declaration, "state_set", _text(declaration.field("name")), (LIFECYCLE,), members))
    return found


def _python_exported_all(top: Any) -> list[tuple[Any, tuple[str, ...]]]:
    """Module-level ``__all__ = [...]`` / ``(...)`` holding string literals (Python public export list)."""
    found: list[tuple[Any, tuple[str, ...]]] = []
    for stmt in top.children():
        if stmt.kind() != "expression_statement":
            continue
        assign = stmt.child(0)
        if assign is None or assign.kind() != "assignment":
            continue
        left, right = assign.field("left"), assign.field("right")
        if left is None or left.kind() != "identifier" or left.text() != "__all__":
            continue
        if right is None or right.kind() not in ("list", "tuple"):
            continue
        names: list[str] = []
        valid = True
        for elem in right.named_children():
            if elem.kind() != "string" or any(c.kind() == "interpolation" for c in elem.children()):
                valid = False
                break
            try:
                val = ast.literal_eval(elem.text())
            except (SyntaxError, ValueError):
                valid = False
                break
            if not isinstance(val, str) or not val:
                valid = False
                break
            names.append(val)
        if valid and names:
            found.append((stmt, tuple(names)))
    return found


def member_items(syntax: str, file: str, lines: list[str], root: Any, offset: int = 0) -> list[ParsedItem]:
    """Items for the members a language defines and CodeGraph does not read; a declaration without members has none."""
    found: list[tuple[Any, str, str, tuple[str, ...], tuple[str, ...]]] = []  # node, kind, name, tokens, members
    top = root.root()
    if syntax == "python":
        for cls in top.find_all(kind="class_definition"):
            member = _python_member(cls)
            if member is not None:
                found.append((member[0], member[1], _text(cls.field("name")), member[2], member[3]))
        for decorated in top.find_all(kind="decorated_definition"):
            function = _child(decorated, "function_definition")
            if function is not None:
                found.append((decorated, "function", _text(function.field("name")), (), ()))
        for stmt, exports in _python_exported_all(top):
            found.append((stmt, "exports", "__all__", (EXPORTED_SYMBOL,), exports))
    elif syntax in _JS_SYNTAX:
        found = _js_members(top, syntax)
    elif syntax == "go":
        for spec in top.find_all(kind="type_spec"):
            struct = _child(spec, "struct_type")
            fields = _child(struct, "field_declaration_list") if struct is not None else None
            names = [
                f.text()
                for decl in (fields.children() if fields is not None else [])
                if decl.kind() == "field_declaration"
                for f in decl.children()
                if f.kind() == "field_identifier"
            ]
            found.append((spec, "struct", _text(spec.field("name")), (), tuple(names)))
    elif syntax == "java":
        for record in top.find_all(kind="record_declaration"):
            params = record.field("parameters")
            names = [_text(p.field("name")) for p in (params.children() if params is not None else []) if p.kind() == "formal_parameter"]
            found.append((record, "entity", _text(record.field("name")), (DOMAIN_ENTITY,), tuple(names)))
    elif syntax == "kotlin":
        for cls in top.find_all(kind="class_declaration"):
            modifiers = _child(cls, "modifiers")
            if modifiers is None or not any(m.kind() == "class_modifier" and m.text() == "data" for m in modifiers.children()):
                continue
            ctor = _child(cls, "primary_constructor")
            names = [
                _text(_child(p, "simple_identifier"))
                for p in (ctor.children() if ctor is not None else [])
                if p.kind() == "class_parameter" and _child(p, "binding_pattern_kind") is not None
            ]
            found.append((cls, "entity", _text(_child(cls, "type_identifier")), (DOMAIN_ENTITY,), tuple(names)))
    items: list[ParsedItem] = []
    for node, kind, name, tokens, members in found:
        if not name or not all(members) or (not members and kind != "function" and syntax not in _JS_SYNTAX):
            continue
        start, end = astgrep.span(node)
        reason = "" if tokens else f"{syntax} {kind} read by ast-grep; what it means is not decided"
        items.append(make_item(file, lines, start, end, kind, name, tokens=tokens, members=members, undecided=reason, offset=offset))
    return items


def with_members(items: list[ParsedItem], members: list[ParsedItem]) -> list[ParsedItem]:
    """``items`` with each item a member item names (same name, overlapping lines) replaced by it."""
    if not members:
        return items
    kept = [i for i in items if not any(i.name == m.name and _overlaps(i, [m]) for m in members)]
    return _sort([*kept, *members])


def _not_read(file: str, lines: list[str], reason: str, offset: int) -> ParsedItem:
    return make_item(file, lines, 1, len(lines), "unparsed", file, undecided=reason, offset=offset)


def astgrep_layer(file: str, text: str, items: list[ParsedItem], line_offset: int = 0) -> list[ParsedItem]:
    """The guard and the members over the items the code index read from ``file``; fail closed without ast-grep."""
    syntax = astgrep.syntax_for_path(file)
    if syntax is None:
        return items
    lines = text.split("\n")
    try:
        root, regions = guarded_ast(syntax, file, text)
    except (RuntimeError, ValueError, TypeError) as exc:
        return [_not_read(file, lines, f"partial syntax errors not checked: {exc}", line_offset)]
    if regions:
        return without_overlaps(items, scoped_errors(file, lines, regions, syntax, line_offset))
    return with_members(items, member_items(syntax, file, lines, root, line_offset))


def code_index_items(
    result: CodeIndexResult,
    file: str,
    text: str,
    line_offset: int = 0,
    *,
    graph: _Graph | None = None,
) -> list[ParsedItem]:
    """Items of a file in a completed code index."""
    lines = text.split("\n")
    if not result.available:
        reason = f"code index unavailable: {result.error}"
        return [_not_read(file, lines, reason, line_offset)]
    graph = graph or _Graph(result)
    path = code_index_path(file)
    indexed = graph.files.get(path) if path is not None else None
    if indexed is None:
        reason = "not in the code index (CodeGraph reads D-LANG code and Vue/Svelte/Astro files of 4 MiB at most)"
        return [_not_read(file, lines, reason, line_offset)]
    message = _parse_error(indexed.errors)
    if message:
        return [error_item(file, lines, f"CodeGraph: {message}", line_offset)]
    items: list[ParsedItem] = []
    for node in graph.nodes.get(indexed.path, []):
        if node.kind in STRUCTURAL_KINDS:
            members = tuple(c.name for c in graph.children.get(node.id, []) if c.kind in MEMBER_KINDS)
            items.append(_symbol(file, lines, node, members, line_offset))
        elif node.kind == "import" and node.name and not node.name.startswith((".", "/")):
            items.append(make_item(file, lines, node.start_line, node.end_line, "import", node.name, offset=line_offset))
    items.sort(key=lambda it: (it.line_start, it.line_end, it.kind, it.name))
    return astgrep_layer(file, text, items, line_offset)


def trusted_edges(result: CodeIndexResult) -> tuple[CodeEdge, ...]:
    """Edges taken as facts: ``contains``, ``imports``, an import- or framework-resolved edge, or one inside a file.

    Every other edge (a cross-file ``exact-match`` guess) and every unresolved reference stays a candidate.
    """
    file_of = {n.id: n.file_path for n in result.nodes}
    return tuple(
        e
        for e in result.edges
        if e.kind in TRUSTED_EDGE_KINDS
        or e.resolved_by in TRUSTED_RESOLVERS
        or (e.source in file_of and file_of.get(e.source) == file_of.get(e.target))
    )


class CodeIndexParser:
    """The Stage 1 parser for the code a code index reads.

    With ``result`` (one index of the whole run) it reads from it; without one, a loose caller's text is indexed alone.
    """

    def __init__(self, result: CodeIndexResult | None = None) -> None:
        self.result = result
        self._graph = _Graph(result) if result is not None and result.available else None

    def parse(self, file: str, text: str, line_offset: int = 0) -> list[ParsedItem]:
        return self.parse_indexed(self.read_index(file, text), file, text, line_offset)

    def read_index(self, file: str, text: str) -> CodeIndexResult:
        """Return the workspace index or read this file once for a loose caller."""
        if self.result is not None:
            return self.result
        try:
            port = app_ports.get_code_index()
        except RuntimeError as exc:
            return CodeIndexResult(available=False, error=str(exc))
        return port.index_text(file, text)

    def parse_indexed(
        self, result: CodeIndexResult, file: str, text: str, line_offset: int = 0
    ) -> list[ParsedItem]:
        """Use the result shared with framework binding."""
        graph = self._graph if result is self.result else None
        return code_index_items(result, file, text, line_offset, graph=graph)


__all__ = [
    "CodeIndexParser",
    "astgrep_layer",
    "code_index_items",
    "extract_embedded_script",
    "guarded_ast",
    "member_items",
    "scoped_errors",
    "trusted_edges",
    "with_members",
    "without_overlaps",
]
