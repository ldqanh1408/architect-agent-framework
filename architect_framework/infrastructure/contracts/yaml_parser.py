"""PyYAML adapter behind ``application.ports.YamlParserPort`` (keeps ``application`` free of ``yaml``)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING, Any

import yaml

if TYPE_CHECKING:
    from architect_framework.application.ports import YamlNode


def _yaml_port_types() -> tuple[Any, Any, Any, Any]:
    from architect_framework.application.ports import (  # noqa: PLC0415
        YamlMappingNode,
        YamlParseError,
        YamlScalarNode,
        YamlSequenceNode,
    )

    return YamlScalarNode, YamlSequenceNode, YamlMappingNode, YamlParseError


def _convert_node(node: yaml.Node, memo: dict[int, YamlNode]) -> YamlNode:
    YamlScalarNode, YamlSequenceNode, YamlMappingNode, YamlParseError = _yaml_port_types()
    cached = memo.get(id(node))
    if cached is not None:
        return cached
    start_line = node.start_mark.line
    end_line = node.end_mark.line
    end_col = node.end_mark.column
    if isinstance(node, yaml.ScalarNode):
        out: YamlNode = YamlScalarNode(
            value=node.value,
            tag=node.tag,
            start_line=start_line,
            end_line=end_line,
            end_column=end_col,
        )
        memo[id(node)] = out
        return out
    if isinstance(node, yaml.SequenceNode):
        seq = YamlSequenceNode(
            value=(),
            flow_style=bool(node.flow_style),
            start_line=start_line,
            end_line=end_line,
            end_column=end_col,
        )
        memo[id(node)] = seq
        seq.value = tuple(_convert_node(item, memo) for item in node.value)
        return seq
    if isinstance(node, yaml.MappingNode):
        mapping = YamlMappingNode(
            value=(),
            flow_style=bool(node.flow_style),
            start_line=start_line,
            end_line=end_line,
            end_column=end_col,
        )
        memo[id(node)] = mapping
        mapping.value = tuple((_convert_node(k, memo), _convert_node(v, memo)) for k, v in node.value)
        return mapping
    raise YamlParseError(f"unsupported YAML node type: {type(node).__name__}")


class YamlParserAdapter:
    """Concrete PyYAML adapter implementing ``YamlParserPort``."""

    def safe_load(self, text: str) -> Any:
        try:
            return yaml.safe_load(text)
        except yaml.YAMLError as exc:
            _, _, _, YamlParseError = _yaml_port_types()
            raise YamlParseError(str(exc)) from exc

    def safe_load_all(self, text: str) -> Iterator[Any]:
        try:
            yield from yaml.safe_load_all(text)
        except yaml.YAMLError as exc:
            _, _, _, YamlParseError = _yaml_port_types()
            raise YamlParseError(str(exc)) from exc

    def compose_all(self, text: str) -> list[YamlNode]:
        try:
            documents = [d for d in yaml.compose_all(text, Loader=yaml.SafeLoader) if d is not None]
        except yaml.YAMLError as exc:
            _, _, _, YamlParseError = _yaml_port_types()
            raise YamlParseError(str(exc)) from exc
        memo: dict[int, YamlNode] = {}
        return [_convert_node(doc, memo) for doc in documents]


__all__ = ["YamlParserAdapter"]
