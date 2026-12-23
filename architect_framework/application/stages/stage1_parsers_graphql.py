"""GraphQL SDL and operation document parser over ``graphql-core`` (S25.50).

This is the only module in the package that imports ``graphql``. Root operation types default to
``Query``, ``Mutation`` and ``Subscription`` and are overridden per operation kind by any
``schema`` / ``extend schema`` block in the file. A syntax error yields a single ``parse_error``
item naming the 1-based line reported by ``graphql-core``.
"""

from __future__ import annotations

from graphql.error import GraphQLSyntaxError
from graphql.language import (
    EnumTypeDefinitionNode,
    EnumTypeExtensionNode,
    FieldNode,
    InputObjectTypeDefinitionNode,
    InputObjectTypeExtensionNode,
    InterfaceTypeDefinitionNode,
    InterfaceTypeExtensionNode,
    Location,
    ObjectTypeDefinitionNode,
    ObjectTypeExtensionNode,
    OperationDefinitionNode,
    OperationType,
    SchemaDefinitionNode,
    SchemaExtensionNode,
    Source,
    get_location,
    parse as parse_graphql,
)

from .stage1_parsers_base import (
    DOMAIN_ENTITY,
    INBOUND_PORT,
    LIFECYCLE,
    ParsedItem,
    error_item,
    make_item,
)

BACKEND_CALL = "backend_call"
_DEFAULT_ROOTS: dict[OperationType, str] = {
    OperationType.QUERY: "Query",
    OperationType.MUTATION: "Mutation",
    OperationType.SUBSCRIPTION: "Subscription",
}
_ENTITY_NODES = (
    InterfaceTypeDefinitionNode,
    InterfaceTypeExtensionNode,
    InputObjectTypeDefinitionNode,
    InputObjectTypeExtensionNode,
)
_ENUM_NODES = (EnumTypeDefinitionNode, EnumTypeExtensionNode)


def _span(source: Source, loc: Location | None) -> tuple[int, int]:
    if loc is None:
        return 1, 1
    start = get_location(source, loc.start).line
    end_loc = get_location(source, loc.end)
    end = end_loc.line - 1 if end_loc.column == 1 and end_loc.line > start else end_loc.line
    return start, max(start, end)


def _root_operations(definitions: tuple[object, ...]) -> dict[str, str]:
    roots = dict(_DEFAULT_ROOTS)
    for defn in definitions:
        if isinstance(defn, (SchemaDefinitionNode, SchemaExtensionNode)):
            for op_type in defn.operation_types:
                roots[op_type.operation] = op_type.type.name.value
    return {type_name: op.value.upper() for op, type_name in roots.items()}


def _operation_name(defn: OperationDefinitionNode) -> str:
    if defn.name is not None:
        return defn.name.value
    first_field = next((sel for sel in defn.selection_set.selections if isinstance(sel, FieldNode)), None)
    return first_field.name.value if first_field is not None else "anonymous"


def _syntax_reason(exc: GraphQLSyntaxError, line_offset: int) -> str:
    if exc.locations:
        line = exc.locations[0].line + line_offset
        return f"GraphQL syntax error at line {line}: {exc.message}"
    return f"GraphQL syntax error: {exc.message}"


class GraphQLParser:
    """Reads GraphQL schemas and operation documents through ``graphql.language.parse``."""

    def parse(self, file: str, text: str, line_offset: int = 0) -> list[ParsedItem]:
        lines = text.split("\n")
        source = Source(text, name=file)
        try:
            doc = parse_graphql(source)
        except GraphQLSyntaxError as exc:
            return [error_item(file, lines, _syntax_reason(exc, line_offset), line_offset)]

        root_ops = _root_operations(doc.definitions)
        items: list[ParsedItem] = []

        def add(loc: Location | None, kind: str, name: str, **kw: object) -> None:
            start, end = _span(source, loc)
            items.append(make_item(file, lines, start, end, kind, name, offset=line_offset, **kw))  # type: ignore[arg-type]

        for defn in doc.definitions:
            if isinstance(defn, (ObjectTypeDefinitionNode, ObjectTypeExtensionNode)):
                type_name = defn.name.value
                op_label = root_ops.get(type_name)
                if op_label is not None:
                    for field in defn.fields:
                        add(field.loc, "endpoint", f"{op_label} {field.name.value}", tokens=(INBOUND_PORT, "graphql_schema"))
                else:
                    members = tuple(field.name.value for field in defn.fields)
                    add(defn.loc, "entity", type_name, tokens=(DOMAIN_ENTITY, "graphql_schema"), members=members)
            elif isinstance(defn, _ENTITY_NODES):
                members = tuple(field.name.value for field in defn.fields)
                add(defn.loc, "entity", defn.name.value, tokens=(DOMAIN_ENTITY, "graphql_schema"), members=members)
            elif isinstance(defn, _ENUM_NODES):
                members = tuple(val.name.value for val in defn.values)
                add(defn.loc, "state_set", defn.name.value, tokens=(LIFECYCLE, "graphql_schema"), members=members)
            elif isinstance(defn, OperationDefinitionNode):
                op_label = defn.operation.value.upper()
                add(defn.loc, "call", f"{op_label} {_operation_name(defn)}", tokens=(BACKEND_CALL,))

        return items


__all__ = ["BACKEND_CALL", "GraphQLParser"]
