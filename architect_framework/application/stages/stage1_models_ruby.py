"""Ruby endpoint models (P06-69, SPEC_25 S25.65): Rails ``config/routes.rb``.

Each model is data for the engine in ``stage1_bindings``. A file is bound by its documented path (``config/routes.rb``
and the ``draw`` files ``config/routes/*.rb``); CodeGraph reads no import there. A route inside a class or a module is
not read (another framework's routes file, such as Hanami's, defines a class).

- Verbs ``get`` .. ``delete``, ``match ... via:`` (one item per method, ``via: :all`` is ``ANY``), ``root`` (``GET``
  at the prefix) and ``mount ..., at:`` / ``mount X => P`` (``ANY``). The path is the first argument (or the key of
  ``'path' => 'controller#action'``), as written.
- ``resources :photos`` / ``resource :profile`` is one ``RESOURCE /<name>`` item whose ``members`` are the documented
  actions in the documented order; the name is the symbol as written, never inflected. ``only:`` / ``except:`` and a
  ``resources`` inside a ``resources`` block (its parameters need the singular) are undecided, with the full action
  list as candidates.
- Same-file prefixes: ``namespace``, ``scope 'path'`` / ``scope path: 'path'`` (``scope module:`` alone changes no
  path) and the ``resources`` / ``resource`` block. ``member do`` (or ``on: :member``) puts ``:id`` after the resource
  path; ``collection do`` adds nothing. A route directly in a ``resources`` block is nested (``:photo_id`` needs the
  singular): undecided.

Simple symbols (``namespace :admin``) use their name as written. The route models skip ``concerns``, ``draw(:name)``
targets, ``direct``, ``resolve``, ``constraints`` and routes made in a loop or by ``define_method``.

The persistence models (P06-71, S25.67) read Active Record table overrides and up to 32 column declarations per
Rails table, including primary keys, timestamps and references.
"""

from __future__ import annotations

from typing import Any

from .stage1_models import Binding, Emit, FrameworkModel, Prefix
from .stage1_parsers_base import DOMAIN_ENTITY, INBOUND_PORT, OUTBOUND_CALL, PERSISTENCE

FRAMEWORK = "web_ruby"
LANGUAGES = frozenset({"ruby"})

_VERBS = ("get", "post", "put", "patch", "delete")
RAILS_VERBS = {
    **{v: v.upper() for v in _VERBS},
    **{f":{v}": v.upper() for v in _VERBS},
    ":all": "ANY",
    "all": "ANY",
}
# The documented actions, in the documented order.
RESOURCES_ACTIONS = ("index", "new", "create", "show", "edit", "update", "destroy")
RESOURCE_ACTIONS = ("new", "create", "show", "edit", "update", "destroy")

_BINDING = Binding(path_globs=("config/routes.rb", "*/config/routes.rb", "config/routes/*.rb", "*/config/routes/*.rb"))
_OUTSIDE_CLASSES = {"not": {"inside": {"stopBy": "end", "any": [{"kind": "class"}, {"kind": "module"}]}}}


def _words(words: Any) -> str:
    return "^(" + "|".join(sorted(words)) + ")$"


def _named(method: str) -> dict[str, Any]:
    return {"has": {"field": "method", "regex": method}}


def _call(method: str, *rules: dict[str, Any]) -> dict[str, Any]:
    """A call of ``method`` (a regex) without a receiver."""
    return {"kind": "call", "all": [_named(method), {"not": {"has": {"field": "receiver", "regex": "."}}}, *rules]}


def _argument(rule: dict[str, Any]) -> dict[str, Any]:
    return {"has": {"field": "arguments", "has": rule}}


def _pair(key: str, value: dict[str, Any]) -> dict[str, Any]:
    """An argument ``key: <value>``."""
    return _argument(
        {
            "kind": "pair",
            "all": [{"has": {"field": "key", "regex": f"^:?{key}$"}}, {"has": {"field": "value", **value}}],
        }
    )


def _in_block_of(method: str, capture: str = "") -> dict[str, Any]:
    """The node is a statement directly in the block of a call of ``method`` (its name captured as ``capture``)."""
    name: dict[str, Any] = {"field": "method", "regex": method}
    if capture:
        name["pattern"] = f"${capture}"
    return {
        "inside": {
            "any": [{"kind": "body_statement"}, {"kind": "block_body"}],
            "inside": {"any": [{"kind": "do_block"}, {"kind": "block"}], "inside": {"kind": "call", "has": name}},
        }
    }


def _optional(rule: dict[str, Any], kind: str) -> dict[str, Any]:
    """``rule`` when it holds (its captures are taken), otherwise any node of ``kind``."""
    return {"any": [rule, {"kind": kind}]}


# The route path: the first argument, or the key of a first ``'path' => 'controller#action'`` argument.
_PATH = {
    "has": {
        "field": "arguments",
        "any": [
            {"has": {"nthChild": 1, "not": {"kind": "pair"}, "pattern": "$PATH"}},
            {"has": {"nthChild": 1, "kind": "pair", "has": {"field": "key", "kind": "string", "pattern": "$PATH"}}},
        ],
    }
}
_ON_MEMBER = _pair("on", {"regex": "^:member$"})
_ON_ANY = _pair("on", {"kind": "simple_symbol"})
# A route directly in a ``resources`` block, with no ``on:``, is nested under the singular parameter: undecided.
_NESTED_ROUTE = _optional({"all": [_in_block_of("^resources$", "NESTED"), {"not": _ON_ANY}]}, "call")


def _route_rule(member: bool) -> dict[str, Any]:
    """The verb calls and ``match ... via:`` methods inside or outside a ``member`` block (``on: :member``)."""
    placed = (
        {"any": [_in_block_of("^member$"), _ON_MEMBER]}
        if member
        else {"not": {"any": [_in_block_of("^member$"), _ON_MEMBER]}}
    )
    extra = [placed] if member else [placed, _NESTED_ROUTE]
    verb_call = _call(_words(_VERBS), {"has": {"field": "method", "pattern": "$VERB"}}, _PATH, *extra)
    match_call = _call("^match$", _PATH, *extra)
    via = {"kind": "pair", "has": {"field": "key", "regex": "^:?via$"}}
    via_method = {
        "kind": "simple_symbol",
        "pattern": "$VERB",
        "any": [
            {"inside": {"field": "value", **via}},
            {"inside": {"kind": "array", "inside": {"field": "value", **via}}},
        ],
        "inside": {"stopBy": "end", **match_call},
    }
    return {"rule": {"all": [{"any": [verb_call, via_method]}, _OUTSIDE_CLASSES]}}


# Same-file prefixes: ``namespace``, ``scope`` with a path, and a ``resources`` / ``resource`` block.
_RAILS_PREFIX = Prefix(
    rules=(
        {
            "rule": _call(
                "^(namespace|resources|resource)$",
                _argument({"nthChild": 1, "pattern": "$PREFIX"}),
                {"has": {"field": "block", "any": [{"kind": "do_block"}, {"kind": "block"}]}},
            )
        },
        {"rule": _call("^scope$", _argument({"nthChild": 1, "kind": "string", "pattern": "$PREFIX"}))},
        {"rule": _call("^scope$", _pair("path", {"pattern": "$PREFIX"}))},
    )
)


def _endpoint(model_id: str, rule: dict[str, Any], **fields: Any) -> FrameworkModel:
    return FrameworkModel(
        model_id=model_id,
        framework=FRAMEWORK,
        languages=LANGUAGES,
        binding=_BINDING,
        rule=rule,
        doc_key=fields.pop("doc_key", model_id),
        prefix=_RAILS_PREFIX,
        **fields,
    )


RAILS_ROUTE = _endpoint(
    "rails.route",
    _route_rule(member=False),
    emit=Emit(kind="endpoint", name="{verb} {path}", tokens=(INBOUND_PORT,), path="PATH", verb_capture="VERB"),
    derivation=("verb_table", "path_join", "documented_default"),
    required=("PATH", "NESTED"),
    verb_table=RAILS_VERBS,
    defaults={"NESTED": ""},
)

RAILS_MEMBER_ROUTE = _endpoint(
    "rails.member_route",
    _route_rule(member=True),
    emit=Emit(kind="endpoint", name="{verb} {path}", tokens=(INBOUND_PORT,), path="PATH", verb_capture="VERB"),
    derivation=("verb_table", "path_join", "token_replacement"),
    doc_key="rails.route",
    required=("PATH",),
    verb_table=RAILS_VERBS,
    # A member route is ``/<resources>/:id/<path>``.
    replacements=((r"^/?", ":id/"),),
)

RAILS_ROOT = _endpoint(
    "rails.root",
    {"rule": {"all": [_call("^root$", {"has": {"field": "arguments", "kind": "argument_list"}}), _OUTSIDE_CLASSES]}},
    emit=Emit(kind="endpoint", name="{verb} {path}", tokens=(INBOUND_PORT,), verb="GET"),
    derivation=("path_join",),
)

RAILS_MOUNT = _endpoint(
    "rails.mount",
    {
        "rule": {
            "all": [
                _call(
                    "^mount$",
                    {
                        "any": [
                            _pair("at", {"pattern": "$PATH"}),
                            _argument({"nthChild": 1, "kind": "pair", "has": {"field": "value", "pattern": "$PATH"}}),
                        ]
                    },
                ),
                _OUTSIDE_CLASSES,
            ]
        }
    },
    emit=Emit(kind="endpoint", name="{verb} {path}", tokens=(INBOUND_PORT,), path="PATH", verb="ANY"),
    derivation=("path_join",),
    required=("PATH",),
)


def _option(key: str, capture: str) -> dict[str, Any]:
    """The whole ``key: [...]`` argument, captured: the actions it lists are not subtracted, so it is never a literal
    and the item stays undecided."""
    option = {"kind": "pair", "has": {"field": "key", "regex": f"^:?{key}$"}, "pattern": f"${capture}"}
    return _optional(_argument(option), "call")


def _resources(model_id: str, method: str, actions: tuple[str, ...]) -> FrameworkModel:
    captures = tuple(f"A_{a.upper()}" for a in actions)
    # in the block of a ``resources``: nested under its singular parameter
    nested = _optional(_in_block_of("^resources$", "NESTED"), "call")
    return _endpoint(
        model_id,
        {
            "rule": {
                "all": [
                    _call(
                        f"^{method}$",
                        _argument({"nthChild": 1, "not": {"kind": "pair"}, "pattern": "$NAME"}),
                        _option("only", "ONLY"),
                        _option("except", "EXCEPT"),
                        nested,
                    ),
                    _OUTSIDE_CLASSES,
                ]
            }
        },
        emit=Emit(kind="endpoint", name="RESOURCE {path}", tokens=(INBOUND_PORT,), path="NAME", members=captures),
        derivation=("path_join", "documented_default"),
        doc_key="rails.resources",
        required=("NAME", "ONLY", "EXCEPT", "NESTED"),
        defaults={"ONLY": "", "EXCEPT": "", "NESTED": "", **dict(zip(captures, actions))},
    )


RAILS_RESOURCES = _resources("rails.resources", "resources", RESOURCES_ACTIONS)
RAILS_RESOURCE = _resources("rails.resource", "resource", RESOURCE_ACTIONS)

_DB_FRAMEWORK = "db_ruby"
_TABLE_TOKENS = (PERSISTENCE, DOMAIN_ENTITY)


def _class_setting(method: str, value: dict[str, Any]) -> dict[str, Any]:
    assignment = {
        "kind": "assignment",
        "all": [
            {"has": {"field": "left", "all": [_named(f"^{method}$"), {"has": {"field": "receiver", "kind": "self"}}]}},
            {"has": {"field": "right", **value}},
        ],
    }
    return {"has": {"kind": "body_statement", "has": assignment}}


def _active_record(model_id: str, emit: Emit, override: bool = False) -> FrameworkModel:
    table = _class_setting("table_name", {"pattern": "$TABLE"})
    return FrameworkModel(
        model_id=model_id,
        framework=_DB_FRAMEWORK,
        languages=LANGUAGES,
        binding=Binding(path_globs=("*",)),
        rule={
            "rule": {
                "kind": "class",
                "all": [
                    {"has": {"field": "name", "pattern": "$NAME"}},
                    {
                        "has": {
                            "kind": "superclass",
                            "has": {"regex": r"^(?:::)?(?:ApplicationRecord|ActiveRecord::Base)$"},
                        }
                    },
                    {"not": _class_setting("abstract_class", {"kind": "true"})},
                    table if override else {"not": table},
                ],
            }
        },
        emit=emit,
        required=("TABLE",) if emit.kind == "table" else (),
        doc_key="activerecord.table_name",
    )


_RAILS_TYPES = (
    "bigint",
    "binary",
    "boolean",
    "column",
    "date",
    "datetime",
    "decimal",
    "float",
    "integer",
    "interval",
    "json",
    "jsonb",
    "numeric",
    "string",
    "text",
    "time",
    "timestamp",
    "uuid",
    "virtual",
)
_RAILS_REFS = ("belongs_to", "references")
_RAILS_BUILDER = {"has": {"field": "receiver", "pattern": "$BUILDER"}}
_RAILS_LITERAL = {"any": [{"kind": "simple_symbol"}, {"kind": "string", "not": {"has": {"kind": "interpolation"}}}]}


def _rails_first(capture: str) -> dict[str, Any]:
    return _argument({"nthChild": 1, "all": [_RAILS_LITERAL, {"pattern": f"${capture}"}]})


def _rails_block(rule: dict[str, Any]) -> dict[str, Any]:
    return {"has": {"any": [{"kind": "do_block"}, {"kind": "block"}], **rule}}


def _rails_column(position: int) -> dict[str, Any]:
    column = {"kind": "call", "all": [_RAILS_BUILDER, _named(_words((*_RAILS_TYPES, *_RAILS_REFS, "timestamps")))]}
    capture = {
        "any": [
            {"all": [_named(_words(_RAILS_TYPES)), _rails_first(f"C{position}")]},
            {
                "all": [
                    _named(_words(_RAILS_REFS)),
                    _rails_first(f"REF{position}"),
                    _optional(
                        {"all": [_pair("polymorphic", {"kind": "true"}), _rails_first(f"POLY{position}")]}, "call"
                    ),
                ]
            },
            {"has": {"field": "method", "regex": "^timestamps$", "pattern": f"$TS{position}"}},
        ]
    }
    return _rails_block(
        {
            "has": {
                "any": [{"kind": "body_statement"}, {"kind": "block_body"}],
                "has": {"all": [column, {"nthChild": {"position": position, "ofRule": column}}, capture]},
            }
        }
    )


def _rails_output(capture: str, replace: str, by: str) -> dict[str, Any]:
    return {"replace": {"source": f"${capture}", "replace": replace, "by": by}}


_RAILS_SLOTS = range(1, 33)
_RAILS_REF_TEXT = r"^[:'\"]([^'\"]+)['\"]?$"
_RAILS_TABLE_RULE = {
    "rule": _call(
        "^create_table$",
        _argument({"nthChild": 1, "not": {"kind": "pair"}, "pattern": "$TABLE"}),
        _optional(
            {
                "all": [
                    {"not": _pair("id", {"kind": "false"})},
                    {
                        "any": [
                            _pair("primary_key", {"pattern": "$PK"}),
                            {"has": {"field": "method", "pattern": "$DEFAULT_ID"}},
                        ]
                    },
                ]
            },
            "call",
        ),
        _optional(
            {
                "all": [
                    _rails_block({"has": {"kind": "block_parameters", "has": {"nthChild": 1, "pattern": "$BUILDER"}}}),
                    *(_optional(_rails_column(n), "call") for n in _RAILS_SLOTS),
                ]
            },
            "call",
        ),
    ),
    "transform": {
        "ID": _rails_output("DEFAULT_ID", "^create_table$", "id"),
        **{
            output: transform
            for n in _RAILS_SLOTS
            for output, transform in {
                f"ID{n}": _rails_output(f"REF{n}", _RAILS_REF_TEXT, "${1}_id"),
                f"TYPE{n}": _rails_output(f"POLY{n}", _RAILS_REF_TEXT, "${1}_type"),
                f"CREATED{n}": _rails_output(f"TS{n}", "^timestamps$", "created_at"),
                f"UPDATED{n}": _rails_output(f"TS{n}", "^timestamps$", "updated_at"),
            }.items()
        },
    },
}
_RAILS_MEMBERS = (
    "PK",
    "ID",
    *(f"{part}{n}" for n in _RAILS_SLOTS for part in ("C", "ID", "TYPE", "CREATED", "UPDATED")),
)


def _rails_table(model_id: str, path: str) -> FrameworkModel:
    return FrameworkModel(
        model_id=model_id,
        framework=_DB_FRAMEWORK,
        languages=LANGUAGES,
        binding=Binding(path_globs=(path, f"*/{path}")),
        rule=_RAILS_TABLE_RULE,
        emit=Emit(kind="table", name="{TABLE}", tokens=_TABLE_TOKENS, members=_RAILS_MEMBERS),
        required=("TABLE",),
        doc_key="rails.create_table",
    )


_NETHTTP_RECEIVER = r"^(?:::)?Net::HTTP$"
_NETHTTP_VERBS = {
    **{verb: verb.upper() for verb in ("get", "head", "post", "put", "patch", "delete", "options", "trace")},
    "get_response": "GET",
    "post_form": "POST",
}


def _nethttp_receiver(*rules: dict[str, Any]) -> dict[str, Any]:
    return {"has": {"field": "receiver", "all": list(rules)}}


_NETHTTP_CLASS = _nethttp_receiver({"regex": _NETHTTP_RECEIVER})
_NETHTTP_INSTANCE = {
    "all": [
        _nethttp_receiver({"pattern": "$HTTP"}),
        {
            "any": [
                {
                    "inside": {
                        "stopBy": "end",
                        "kind": "program",
                        "has": {
                            "stopBy": "end",
                            "kind": "assignment",
                            "all": [
                                {"has": {"field": "left", "pattern": "$HTTP"}},
                                {"has": {"field": "right", "kind": "call", "all": [_NETHTTP_CLASS, _named("^new$")]}},
                            ],
                        },
                    }
                },
                {
                    "inside": {
                        "stopBy": "end",
                        "any": [{"kind": "do_block"}, {"kind": "block"}],
                        "all": [
                            {"has": {"kind": "block_parameters", "has": {"nthChild": 1, "pattern": "$HTTP"}}},
                            {"inside": {"kind": "call", "all": [_NETHTTP_CLASS, _named("^start$")]}},
                        ],
                    }
                },
            ]
        },
    ]
}
_NETHTTP_URL = _argument(
    {
        "nthChild": 1,
        "any": [
            _call("^URI$", _argument({"nthChild": 1, "pattern": "$URL"})),
            {
                "kind": "call",
                "all": [
                    _nethttp_receiver({"regex": r"^(?:::)?URI$"}),
                    _named("^parse$"),
                    _argument({"nthChild": 1, "pattern": "$URL"}),
                ],
            },
            {"pattern": "$URL"},
        ],
    }
)
RUBY_HTTP_CLIENT = FrameworkModel(
    model_id="ruby.nethttp",
    framework="client",
    languages=LANGUAGES,
    binding=Binding(imports=("net/http",), path_globs=("*.rb",)),
    rule={
        "rule": {
            "kind": "call",
            "all": [
                {"has": {"field": "method", "regex": _words(_NETHTTP_VERBS), "pattern": "$METHOD"}},
                {"any": [_NETHTTP_CLASS, _NETHTTP_INSTANCE]},
                _NETHTTP_URL,
            ],
        }
    },
    emit=Emit(
        kind="call",
        name="{verb} {path}",
        path="URL",
        verb_capture="METHOD",
        url=True,
        absolute_tokens=(OUTBOUND_CALL,),
        relative_tokens=(OUTBOUND_CALL,),
    ),
    required=("URL",),
    derivation=("template_path", "verb_table"),
    verb_table=_NETHTTP_VERBS,
    doc_key="ruby.nethttp",
)


MODELS: tuple[FrameworkModel, ...] = (
    RAILS_ROUTE,
    RAILS_MEMBER_ROUTE,
    RAILS_ROOT,
    RAILS_MOUNT,
    RAILS_RESOURCES,
    RAILS_RESOURCE,
    _active_record(
        "activerecord.model", Emit(kind="table", name="{TABLE}", tokens=_TABLE_TOKENS, declaration="NAME"), True
    ),
    _active_record(
        "activerecord.entity", Emit(kind="entity", name="{NAME}", tokens=(DOMAIN_ENTITY,), declaration="NAME")
    ),
    _active_record(
        "activerecord.pluralised_table", Emit(kind="table", name="{NAME}", tokens=(PERSISTENCE,), declaration="NAME")
    ),
    _rails_table("rails.schema", "db/schema.rb"),
    _rails_table("rails.migration", "db/migrate/*.rb"),
    RUBY_HTTP_CLIENT,
)

__all__ = ["FRAMEWORK", "LANGUAGES", "MODELS"]
