"""OpenAPI, AsyncAPI and JSON Schema parser over the YAML node tree (JSON is read as YAML, keeping line marks)."""

from __future__ import annotations

from pathlib import PurePosixPath

from architect_framework.application import ports as app_ports
from architect_framework.application.ports import (
    YamlMappingNode,
    YamlNode,
    YamlParseError,
    YamlScalarNode,
    YamlSequenceNode,
)

from .stage1_parsers_base import (
    AUTHORIZATION,
    DOMAIN_ENTITY,
    INBOUND_PORT,
    LIFECYCLE,
    OUTBOUND_CALL,
    ParsedItem,
    error_item,
    make_item,
)

# The operation keys the OpenAPI specification itself defines on a path item.
ACCESS_CONTROL = "access_control"
DEPLOYABLE_UNIT = "deployable_unit"
_HTTP_METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")
_SCHEMA_ROOT_KEYS = {"$schema", "properties", "$defs", "definitions", "type", "enum"}
_AVRO_TYPES = {"record", "enum"}
_CHOICE_KEYS = ("oneOf", "anyOf")
# Core Kubernetes workload (apiVersion, kind) pairs (S25.53); both keys must match so CRDs are excluded.
_K8S_WORKLOADS = frozenset(
    {
        ("apps/v1", "Deployment"),
        ("apps/v1", "StatefulSet"),
        ("apps/v1", "DaemonSet"),
        ("apps/v1", "ReplicaSet"),
        ("batch/v1", "Job"),
        ("batch/v1", "CronJob"),
        ("v1", "Pod"),
    }
)
# Default filenames defined by the Compose Specification (S25.53).
_COMPOSE_FILENAMES = frozenset({"compose.yaml", "compose.yml", "docker-compose.yaml", "docker-compose.yml"})
PUBLISHED_EVENT = "published_event"
CONSUMED_EVENT = "consumed_event"
_ASYNCAPI_V2_OPS = {"subscribe": PUBLISHED_EVENT, "publish": CONSUMED_EVENT}
_ASYNCAPI_V3_ACTIONS = {"send": PUBLISHED_EVENT, "receive": CONSUMED_EVENT}


def _map(node: YamlNode | None) -> dict[str, tuple[YamlNode, YamlNode]]:
    if not isinstance(node, YamlMappingNode):
        return {}
    return {k.value: (k, v) for k, v in node.value if isinstance(k, YamlScalarNode)}


def _scalars(node: YamlNode | None) -> tuple[str, ...]:
    if not isinstance(node, YamlSequenceNode):
        return ()
    return tuple(str(n.value) for n in node.value if isinstance(n, YamlScalarNode))


def _non_null_scalar(node: YamlNode | None) -> str:
    if not isinstance(node, YamlScalarNode) or node.tag == "tag:yaml.org,2002:null":
        return ""
    return str(node.value).strip()


def _required(security: YamlNode | None) -> bool:
    """True when a security list makes auth required: non-empty and every requirement object non-empty.

    An empty list removes auth, and an empty requirement object (``{}``) makes it optional (OAS 3.1, Swagger 2).
    """
    if not isinstance(security, YamlSequenceNode) or not security.value:
        return False
    return all(isinstance(req, YamlMappingNode) and req.value for req in security.value)


def _resolve(doc: YamlNode, ref: str) -> YamlNode | None:
    """The node a local JSON pointer (``#/...``) names inside this document, or None."""
    node: YamlNode | None = doc
    for part in ref[2:].split("/") if ref != "#" else ():
        node = _map(node).get(part.replace("~1", "/").replace("~0", "~"), (None, None))[1]
    return node


def _span_end(node: YamlNode) -> int:
    return node.end_line + (1 if node.end_column > 0 else 0)


def _span(node: YamlNode) -> tuple[int, int]:
    return node.start_line + 1, max(_span_end(node), node.start_line + 1)


def _last_end(node: YamlNode) -> int:
    """1-based inclusive last line of ``node``, avoiding PyYAML's lookahead end_mark on block collections."""
    if isinstance(node, YamlMappingNode) and node.value and not node.flow_style:
        k, v = node.value[-1]
        return max(_span_end(k), _last_end(v))
    if isinstance(node, YamlSequenceNode) and node.value and not node.flow_style:
        return _last_end(node.value[-1])
    return _span_end(node)


def _entry_span(key: YamlNode, value: YamlNode) -> tuple[int, int]:
    """1-based inclusive line span of a ``key: value`` mapping entry."""
    start = key.start_line + 1
    return start, max(_last_end(value), start)


def _ref_reason(name: str, refs: dict[str, list[str]]) -> str:
    if refs["external"]:
        return f"schema `{name}` refers to `{refs['external'][0]}` outside this file; the reference is not followed"
    return f"schema `{name}` refers to `{refs['missing'][0]}`, which this document does not define"


def _empty_reason(name: str, fields: dict[str, tuple[YamlNode, YamlNode]], refs: dict[str, list[str]]) -> str:
    for key in _CHOICE_KEYS:
        choice = fields.get(key, (None, None))[1]
        if isinstance(choice, YamlSequenceNode):
            return (
                f"schema `{name}` is a choice of {len(choice.value)} alternatives ({key}); "
                "meaning is not decided by structure"
            )
    if refs["cycle"]:
        return (
            f"schema `{name}` composes only through the reference cycle at `{refs['cycle'][0]}` and declares "
            "no properties; meaning is not decided"
        )
    return "schema declares no properties and no enum; meaning is not decided"


class _Walker:
    def __init__(self, file: str, lines: list[str], offset: int) -> None:
        self.file, self.lines, self.offset = file, lines, offset
        self.items: list[ParsedItem] = []
        self.doc: YamlNode | None = None

    def add(self, node: YamlNode, kind: str, name: str, **kw: object) -> None:
        start, end = _span(node)
        self.items.append(make_item(self.file, self.lines, start, end, kind, name, offset=self.offset, **kw))  # type: ignore[arg-type]

    def add_span(self, start: int, end: int, kind: str, name: str, **kw: object) -> None:
        self.items.append(make_item(self.file, self.lines, start, end, kind, name, offset=self.offset, **kw))  # type: ignore[arg-type]

    def members(self, node: YamlNode | None, seen: dict[int, bool], refs: dict[str, list[str]]) -> list[str]:
        """Property names of a schema: its ``$ref`` and ``allOf`` branches, then its own properties.

        Only local refs are followed, each node once; ``seen`` marks the nodes still open, so a ref back to one
        of them is a cycle. ``refs`` collects the external, unresolved and cyclic refs.
        """
        if node is None or id(node) in seen:
            return []
        seen[id(node)] = True
        fields = _map(node)
        all_of = fields.get("allOf", (None, None))[1]
        branches = list(all_of.value) if isinstance(all_of, YamlSequenceNode) else []
        ref = fields.get("$ref", (None, None))[1]
        if isinstance(ref, YamlScalarNode):
            branches.insert(0, ref)
        names: list[str] = []
        for branch in branches:
            target: YamlNode | None = branch
            if isinstance(branch, YamlScalarNode):
                pointer = str(branch.value)
                if not pointer.startswith("#"):
                    refs["external"].append(pointer)
                    continue
                resolved = _resolve(self.doc, pointer) if self.doc is not None else None
                if resolved is None:
                    refs["missing"].append(pointer)
                    continue
                if seen.get(id(resolved)):
                    refs["cycle"].append(pointer)
                    continue
                target = resolved
            names.extend(self.members(target, seen, refs))
        names.extend(_map(fields["properties"][1]) if "properties" in fields else ())
        seen[id(node)] = False
        return list(dict.fromkeys(names))

    def schema(self, name: str, node: YamlNode) -> None:
        fields = _map(node)
        props = _map(fields["properties"][1]) if "properties" in fields else {}
        refs: dict[str, list[str]] = {"external": [], "missing": [], "cycle": []}
        members = self.members(node, {}, refs)
        unresolved = bool(refs["external"] or refs["missing"])
        if unresolved:
            self.add(node, "schema", name, undecided=_ref_reason(name, refs))
        elif members:
            self.add(node, "entity", name, tokens=(DOMAIN_ENTITY,), members=tuple(members))
        if "enum" in fields:
            self.add(fields["enum"][1], "state_set", name, tokens=(LIFECYCLE,), members=_scalars(fields["enum"][1]))
        for prop, (_, value) in props.items():
            enum = _map(value).get("enum")
            if enum:
                self.add(value, "state_set", f"{name}.{prop}", tokens=(LIFECYCLE,), members=_scalars(enum[1]))
        if not unresolved and not members and "enum" not in fields:
            self.add(node, "schema", name, undecided=_empty_reason(name, fields, refs))

    def manifest(self, node: YamlNode, root: dict[str, tuple[YamlNode, YamlNode]]) -> None:
        """A Kubernetes-style manifest: core workloads emit ``deployable_unit``; other manifests stay undecided."""
        api_node, kind_node = root["apiVersion"][1], root["kind"][1]
        api_version = str(api_node.value) if isinstance(api_node, YamlScalarNode) else ""
        kind = str(kind_node.value) if isinstance(kind_node, YamlScalarNode) else ""
        meta = _map(root["metadata"][1]) if "metadata" in root else {}
        name_node = meta.get("name", (None, None))[1]
        name = (str(name_node.value) if isinstance(name_node, YamlScalarNode) else "") or kind
        if (api_version, kind) in _K8S_WORKLOADS:
            self.add(node, "resource", f"{kind}/{name}", tokens=(DEPLOYABLE_UNIT, "kubernetes"))
            return
        reason = f"kubernetes `{kind}/{name}`; meaning is not decided by structure"
        self.add(node, "resource", f"{kind}/{name}", undecided=reason)

    def compose(self, node: YamlNode, root: dict[str, tuple[YamlNode, YamlNode]]) -> None:
        """A Compose file with a default filename: each key under ``services`` is a ``deployable_unit`` service."""
        services = _map(root["services"][1])
        if not services:
            self.add(node, "document", self.file, undecided="compose file declares no services; structure is not decided")
            return
        for svc_name, (key_node, val_node) in services.items():
            start, end = _entry_span(key_node, val_node)
            self.add_span(start, end, "service", svc_name, tokens=(DEPLOYABLE_UNIT,))

    def avro(self, node: YamlNode, root: dict[str, tuple[YamlNode, YamlNode]]) -> None:
        """An Avro record is an entity of its fields; an Avro enum is a closed set of symbols."""
        name = str(getattr(root["name"][1], "value", ""))
        if root["type"][1].value == "enum":
            self.add(
                node, "state_set", name, tokens=(LIFECYCLE,), members=_scalars(root.get("symbols", (None, None))[1])
            )
            return
        members = tuple(
            str(getattr(_map(f).get("name", (None, None))[1], "value", ""))
            for f in (
                root["fields"][1].value if "fields" in root and isinstance(root["fields"][1], YamlSequenceNode) else ()
            )
        )
        self.add(node, "entity", name, tokens=(DOMAIN_ENTITY,), members=tuple(m for m in members if m))

    def operation(self, path: str, method: str, node: YamlNode, root_security: YamlNode | None) -> None:
        fields = _map(node)
        security = fields["security"][1] if "security" in fields else root_security
        tokens = (INBOUND_PORT, AUTHORIZATION, ACCESS_CONTROL) if _required(security) else (INBOUND_PORT,)
        self.add(node, "endpoint", f"{method.upper()} {path}", tokens=tokens)
        for cb_name, (_, cb) in _map(fields["callbacks"][1]).items() if "callbacks" in fields else ():
            self.add(cb, "callback", f"{method.upper()} {path} {cb_name}", tokens=(OUTBOUND_CALL, "webhook_adapter"))

    def openapi(self, root: dict[str, tuple[YamlNode, YamlNode]]) -> None:
        for path, (_, item) in _map(root["paths"][1]).items() if "paths" in root else ():
            for method, (_, op) in _map(item).items():
                if method in _HTTP_METHODS:
                    self.operation(path, method, op, root.get("security", (None, None))[1])
        if "webhooks" in root:
            self.add(
                root["webhooks"][1],
                "webhooks",
                "webhooks",
                undecided="webhooks: direction of the call is not decided by structure",
            )
        components = _map(root["components"][1]) if "components" in root else {}
        for pool in (components.get("securitySchemes"), root.get("securityDefinitions")):
            for scheme, (_, node) in _map(pool[1]).items() if pool else ():
                self.add(node, "security_scheme", scheme, tokens=(AUTHORIZATION, ACCESS_CONTROL))
        pools = [components.get("schemas"), root.get("definitions")]
        for pool in pools:
            for name, (_, node) in _map(pool[1]).items() if pool else ():
                self.schema(name, node)

    def _asyncapi_channel_address(
        self, op_id: str, op_fields: dict[str, tuple[YamlNode, YamlNode]]
    ) -> tuple[str | None, str]:
        """Resolve an AsyncAPI 3.x operation channel to its address or channel key."""
        channel_entry = op_fields.get("channel")
        if channel_entry is None:
            return None, f"operation `{op_id}` declares no channel; meaning is not decided"
        ch_fields = _map(channel_entry[1])
        ref_entry = ch_fields.get("$ref")
        if ref_entry is not None and isinstance(ref_entry[1], YamlScalarNode):
            ref = str(ref_entry[1].value)
            if not ref.startswith("#"):
                return None, f"operation `{op_id}` refers to `{ref}` outside this file; the reference is not followed"
            target = _resolve(self.doc, ref) if self.doc is not None else None
            if target is None:
                return None, f"operation `{op_id}` refers to `{ref}`, which this document does not define"
            address = _non_null_scalar(_map(target).get("address", (None, None))[1])
            if address:
                return address, ""
            parts = [p.replace("~1", "/").replace("~0", "~") for p in ref[2:].split("/")] if ref != "#" else []
            return (parts[-1] if parts and parts[-1] else op_id), ""
        address = _non_null_scalar(ch_fields.get("address", (None, None))[1])
        return (address or op_id), ""

    def asyncapi(self, root: dict[str, tuple[YamlNode, YamlNode]]) -> None:
        """AsyncAPI 2.x (channels subscribe/publish) and 3.x (operations send/receive) plus components.schemas."""
        version = _non_null_scalar(root["asyncapi"][1])
        if version.startswith("2."):
            for channel, (_, item) in _map(root["channels"][1]).items() if "channels" in root else ():
                for op_key, (_, op_node) in _map(item).items():
                    token = _ASYNCAPI_V2_OPS.get(op_key)
                    if token is not None:
                        self.add(op_node, "event", channel, tokens=(token, "asyncapi"))
        elif version.startswith("3."):
            for op_id, (_, op_node) in _map(root["operations"][1]).items() if "operations" in root else ():
                op_fields = _map(op_node)
                action = _non_null_scalar(op_fields.get("action", (None, None))[1])
                token = _ASYNCAPI_V3_ACTIONS.get(action)
                if token is None:
                    continue
                address, err = self._asyncapi_channel_address(op_id, op_fields)
                if err or not address:
                    self.add(
                        op_node, "event", op_id, undecided=err or f"operation `{op_id}` has no channel address"
                    )
                else:
                    self.add(op_node, "event", address, tokens=(token, "asyncapi"))
        else:
            anchor = self.doc if self.doc is not None else root["asyncapi"][1]
            self.add(
                anchor,
                "document",
                self.file,
                undecided=f"asyncapi version `{version or 'unknown'}` is not supported; structure is not decided",
            )
            return
        components = _map(root["components"][1]) if "components" in root else {}
        schemas = components.get("schemas")
        for name, (_, node) in _map(schemas[1]).items() if schemas else ():
            self.schema(name, node)


class SchemaDocumentParser:
    """Reads OpenAPI (``openapi``/``swagger``), AsyncAPI (``asyncapi``) and JSON Schema documents; other documents are undecided."""

    def parse(self, file: str, text: str, line_offset: int = 0) -> list[ParsedItem]:
        lines = text.split("\n")
        try:
            documents = app_ports.get_yaml_parser().compose_all(text)
        except YamlParseError as exc:
            return [error_item(file, lines, f"document does not parse: {str(exc).splitlines()[0]}", line_offset)]
        if not documents:
            return [error_item(file, lines, "empty document", line_offset)]
        walker = _Walker(file, lines, line_offset)
        for root_node in documents:
            walker.doc = root_node
            self._document(walker, file, root_node)
        return walker.items

    @staticmethod
    def _document(walker: _Walker, file: str, root_node: YamlNode) -> None:
        root = _map(root_node)
        if not root:
            walker.add(root_node, "document", file, undecided="document root is not a non-empty mapping")
        elif "openapi" in root or "swagger" in root:
            walker.openapi(root)
        elif "asyncapi" in root:
            walker.asyncapi(root)
        elif "apiVersion" in root and "kind" in root:
            walker.manifest(root_node, root)
        elif (
            PurePosixPath(file.replace("\\", "/")).name.lower() in _COMPOSE_FILENAMES
            and "services" in root
            and isinstance(root["services"][1], YamlMappingNode)
        ):
            walker.compose(root_node, root)
        elif (
            "type" in root
            and isinstance(root["type"][1], YamlScalarNode)
            and root["type"][1].value in _AVRO_TYPES
            and "name" in root
        ):
            walker.avro(root_node, root)
        elif _SCHEMA_ROOT_KEYS & set(root):
            title = (
                root["title"][1].value
                if "title" in root and isinstance(root["title"][1], YamlScalarNode)
                else PurePosixPath(file).stem
            )
            walker.schema(str(title), root_node)
            for key in ("$defs", "definitions"):
                for name, (_, node) in _map(root[key][1]).items() if key in root else ():
                    walker.schema(name, node)
        else:
            walker.add(
                root_node,
                "document",
                file,
                undecided="not an OpenAPI or JSON Schema document; structure is not decided",
            )
