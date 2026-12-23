"""Stage 1 Protocol Buffers parser backed by ``proto-schema-parser`` ANTLR grammar (P06-87, S25.73).

This is the sole module in ``architect_framework`` that imports ``proto_schema_parser`` or ``antlr4``.
Supports proto2, proto3, and Protobuf Editions (including nested messages and enums).
All line numbers come directly from ANTLR ``ParserRuleContext.start.line`` / ``stop.line`` (1-based inclusive);
missing or invalid line spans fail closed without ``str.find`` line guessing.
"""

from __future__ import annotations

from typing import Any

from antlr4 import CommonTokenStream, InputStream
from antlr4.error.ErrorListener import ErrorListener
from proto_schema_parser.antlr.ProtobufLexer import ProtobufLexer
from proto_schema_parser.antlr.ProtobufParser import ProtobufParser
from proto_schema_parser.antlr.ProtobufParserVisitor import ProtobufParserVisitor

from .stage1_parsers_base import DOMAIN_ENTITY, INBOUND_PORT, LIFECYCLE, ParsedItem, error_item, make_item

_EMPTY_SCHEMA_REASON = "Protobuf schema declares no service, message, or enum"


class _CollectingErrorListener(ErrorListener):
    """Captures ANTLR lexer and parser syntax errors with exact 1-based line and column."""

    def __init__(self) -> None:
        super().__init__()
        self.errors: list[tuple[int, int, str]] = []

    def syntaxError(  # noqa: N802 - ANTLR ErrorListener API method name
        self,
        recognizer: Any,
        offendingSymbol: Any,  # noqa: N803
        line: int,
        column: int,
        msg: str,
        e: Any,
    ) -> None:
        self.errors.append((int(line), int(column), str(msg)))


def _clean_ident(ctx: Any) -> str:
    if ctx is None:
        return ""
    text = str(ctx.getText()).strip()
    if not text or "<missing" in text:
        return ""
    return text


def _span_of(ctx: Any, line_count: int) -> tuple[int, int] | None:
    start_tok = getattr(ctx, "start", None)
    stop_tok = getattr(ctx, "stop", None)
    if start_tok is None or stop_tok is None:
        return None
    start = getattr(start_tok, "line", 0)
    end = getattr(stop_tok, "line", 0)
    if not isinstance(start, int) or not isinstance(end, int):
        return None
    if start < 1 or end < start or end > line_count:
        return None
    return start, end


def _has_error_in_span(start: int, end: int, error_lines: set[int]) -> bool:
    return any(start <= err_line <= end for err_line in error_lines)


def _direct_message_fields(ctx: ProtobufParser.MessageDeclContext) -> tuple[str, ...]:
    """Direct field names of a ``message`` (including ``map``, ``oneof``, and proto2 ``group`` fields)."""
    members: list[str] = []
    for elem in ctx.messageElement() or ():
        field_decl = elem.messageFieldDecl()
        if field_decl is not None:
            card = field_decl.fieldDeclWithCardinality()
            name = _clean_ident(card.fieldName()) if card is not None else _clean_ident(field_decl.fieldName())
            if name:
                members.append(name)
            continue
        map_decl = elem.mapFieldDecl()
        if map_decl is not None:
            name = _clean_ident(map_decl.fieldName())
            if name:
                members.append(name)
            continue
        oneof_decl = elem.oneofDecl()
        if oneof_decl is not None:
            for oneof_elem in oneof_decl.oneofElement() or ():
                oneof_field = oneof_elem.oneofFieldDecl()
                if oneof_field is not None:
                    name = _clean_ident(oneof_field.fieldName())
                    if name:
                        members.append(name)
                    continue
                oneof_group = oneof_elem.oneofGroupDecl()
                if oneof_group is not None and hasattr(oneof_group, "fieldName"):
                    name = _clean_ident(oneof_group.fieldName())
                    if name:
                        members.append(name)
            continue
        group_decl = elem.groupDecl()
        if group_decl is not None and hasattr(group_decl, "fieldName"):
            name = _clean_ident(group_decl.fieldName())
            if name:
                members.append(name)
    return tuple(members)


def _direct_enum_values(ctx: ProtobufParser.EnumDeclContext) -> tuple[str, ...]:
    values: list[str] = []
    for elem in ctx.enumElement() or ():
        val_decl = elem.enumValueDecl()
        if val_decl is not None:
            name = _clean_ident(val_decl.enumValueName())
            if name:
                values.append(name)
    return tuple(values)


class _ProtoVisitor(ProtobufParserVisitor):
    """Extracts anchored ``ParsedItem`` entries from an ANTLR ``ProtobufParser`` parse tree."""

    def __init__(
        self,
        file: str,
        lines: list[str],
        line_offset: int,
        error_lines: set[int],
    ) -> None:
        self._file = file
        self._lines = lines
        self._offset = line_offset
        self._error_lines = error_lines
        self._scope: list[str] = []
        self._service: str = ""
        self.items: list[ParsedItem] = []

    def _qualified(self, name: str) -> str:
        return ".".join((*self._scope, name)) if self._scope else name

    def _fail_closed_span(self, kind: str, name: str) -> None:
        self.items.append(
            make_item(
                self._file,
                self._lines,
                1,
                len(self._lines),
                kind,
                name,
                undecided=f"ANTLR line span unavailable for protobuf {kind} {name!r}",
                offset=self._offset,
            )
        )

    def visitServiceDecl(self, ctx: ProtobufParser.ServiceDeclContext) -> None:  # noqa: N802
        service_name = _clean_ident(ctx.serviceName())
        if not service_name:
            return
        previous = self._service
        self._service = service_name
        try:
            for elem in ctx.serviceElement() or ():
                method = elem.methodDecl()
                if method is not None:
                    self.visitMethodDecl(method)
        finally:
            self._service = previous

    def visitMethodDecl(self, ctx: ProtobufParser.MethodDeclContext) -> None:  # noqa: N802
        method_name = _clean_ident(ctx.methodName())
        if not self._service or not method_name:
            return
        span = _span_of(ctx, len(self._lines))
        endpoint_name = f"RPC {self._service}.{method_name}"
        if span is None:
            self._fail_closed_span("endpoint", endpoint_name)
            return
        start, end = span
        if _has_error_in_span(start, end, self._error_lines):
            return
        self.items.append(
            make_item(
                self._file,
                self._lines,
                start,
                end,
                "endpoint",
                endpoint_name,
                tokens=(INBOUND_PORT, "grpc_proto"),
                offset=self._offset,
            )
        )

    def visitMessageDecl(self, ctx: ProtobufParser.MessageDeclContext) -> None:  # noqa: N802
        msg_name = _clean_ident(ctx.messageName())
        if not msg_name:
            return
        qualified = self._qualified(msg_name)
        span = _span_of(ctx, len(self._lines))
        if span is None:
            self._fail_closed_span("entity", qualified)
        else:
            start, end = span
            if not _has_error_in_span(start, end, self._error_lines):
                self.items.append(
                    make_item(
                        self._file,
                        self._lines,
                        start,
                        end,
                        "entity",
                        qualified,
                        tokens=(DOMAIN_ENTITY, "grpc_proto"),
                        members=_direct_message_fields(ctx),
                        offset=self._offset,
                    )
                )
        self._scope.append(msg_name)
        try:
            for elem in ctx.messageElement() or ():
                nested_msg = elem.messageDecl()
                if nested_msg is not None:
                    self.visitMessageDecl(nested_msg)
                    continue
                nested_enum = elem.enumDecl()
                if nested_enum is not None:
                    self.visitEnumDecl(nested_enum)
        finally:
            self._scope.pop()

    def visitEnumDecl(self, ctx: ProtobufParser.EnumDeclContext) -> None:  # noqa: N802
        enum_name = _clean_ident(ctx.enumName())
        if not enum_name:
            return
        qualified = self._qualified(enum_name)
        span = _span_of(ctx, len(self._lines))
        if span is None:
            self._fail_closed_span("state_set", qualified)
            return
        start, end = span
        if _has_error_in_span(start, end, self._error_lines):
            return
        self.items.append(
            make_item(
                self._file,
                self._lines,
                start,
                end,
                "state_set",
                qualified,
                tokens=(LIFECYCLE,),
                members=_direct_enum_values(ctx),
                offset=self._offset,
            )
        )


class ProtoParser:
    """Stage 1 parser for ``.proto`` files and ``proto`` / ``protobuf`` Markdown code fences."""

    def parse(self, file: str, text: str, line_offset: int = 0) -> list[ParsedItem]:
        normalized = text.replace("\r\n", "\n").replace("\r", "\n")
        if not normalized.strip():
            return []
        lines = normalized.split("\n")
        listener = _CollectingErrorListener()
        try:
            lexer = ProtobufLexer(InputStream(normalized))
            lexer.removeErrorListeners()
            lexer.addErrorListener(listener)
            stream = CommonTokenStream(lexer)
            parser = ProtobufParser(stream)
            parser.removeErrorListeners()
            parser.addErrorListener(listener)
            tree = parser.file_()
        except (ValueError, RuntimeError, RecursionError, IndexError, AttributeError) as exc:
            return [error_item(file, lines, f"protobuf parser failed: {exc}", line_offset)]

        error_lines: set[int] = set()
        error_items: list[ParsedItem] = []
        for raw_line, col, msg in listener.errors:
            clamped = max(1, min(raw_line, len(lines)))
            if clamped in error_lines:
                continue
            error_lines.add(clamped)
            reported_line = clamped + line_offset
            reason = f"protobuf syntax error at line {reported_line}:{col}: {msg}"
            error_items.append(
                make_item(
                    file,
                    lines,
                    clamped,
                    clamped,
                    "parse_error",
                    file,
                    undecided=reason,
                    offset=line_offset,
                )
            )

        visitor = _ProtoVisitor(file, lines, line_offset, error_lines)
        visitor.visit(tree)

        items = sorted([*visitor.items, *error_items], key=lambda item: (item.line_start, item.line_end))
        if not items:
            return [
                make_item(
                    file,
                    lines,
                    1,
                    len(lines),
                    "schema",
                    file,
                    undecided=_EMPTY_SCHEMA_REASON,
                    offset=line_offset,
                )
            ]
        return items


__all__ = ["ProtoParser"]
