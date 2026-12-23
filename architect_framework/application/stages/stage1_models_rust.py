"""Rust endpoint models (P06-69, SPEC_25 S25.65): Axum ``Router`` builder chains.

Each model is data for the engine in ``stage1_bindings``. A file is bound by an ``axum`` import the code index read
(``use axum::...``; CodeGraph's import node is the crate). ``Router::new().route(P, get(h).post(h))`` is read once per
method: the method router functions ``get`` .. ``trace`` and ``any`` (``ANY``), called bare or by path
(``axum::routing::get``), and their chained methods (``.post(h)``). Only the method router chain itself is read: a
``get`` call inside a handler closure is not a method.

``.nest(P, sub)`` is a same-file prefix of the routes of ``sub``: a router built in place, a ``let`` variable, or a
same-file function call ``nest(P, routes())`` (the routes inside the function). ``merge`` adds no prefix. Not
modelled: ``route_service``, ``nest_service``, ``fallback``, ``on(MethodFilter::...)``.
"""

from __future__ import annotations

from typing import Any

from .stage1_models import Binding, Emit, FrameworkModel, Prefix
from .stage1_parsers_base import DOMAIN_ENTITY, INBOUND_PORT, OUTBOUND_CALL, PERSISTENCE

FRAMEWORK = "web_rust"
LANGUAGES = frozenset({"rust"})

AXUM_VERBS = {
    "get": "GET",
    "post": "POST",
    "put": "PUT",
    "patch": "PATCH",
    "delete": "DELETE",
    "head": "HEAD",
    "options": "OPTIONS",
    "trace": "TRACE",
    "any": "ANY",
}
# The nodes a method router chain ``get(h).post(h)`` (or ``axum::routing::get(h)``) is made of.
_CHAIN = ("call_expression", "field_expression", "scoped_identifier")


def _words(words: Any) -> str:
    return "^(" + "|".join(sorted(words)) + ")$"


def _builder_call(method: str, *rules: dict[str, Any]) -> dict[str, Any]:
    """A call ``<x>.<method>(...)`` with ``rules`` over it."""
    return {
        "kind": "call_expression",
        "all": [
            {
                "has": {
                    "field": "function",
                    "kind": "field_expression",
                    "has": {"field": "field", "regex": f"^{method}$"},
                }
            },
            *rules,
        ],
    }


def _argument(n: int, rule: dict[str, Any]) -> dict[str, Any]:
    return {"has": {"field": "arguments", "has": {"nthChild": n, **rule}}}


def _called(rule: dict[str, Any]) -> dict[str, Any]:
    """``rule`` is the function of a call."""
    return {"inside": {"field": "function", "kind": "call_expression", **rule}}


AXUM_ROUTE = FrameworkModel(
    model_id="axum.route",
    framework=FRAMEWORK,
    languages=LANGUAGES,
    binding=Binding(imports=("axum",)),
    # One match per method name of the chain in the second argument of ``.route($PATH, ...)``; the chain is reached
    # through calls, fields and paths only.
    rule={
        "rule": {
            "all": [
                {"any": [{"kind": "identifier"}, {"kind": "field_identifier"}]},
                {"regex": _words(AXUM_VERBS), "pattern": "$VERB"},
                {
                    "any": [
                        _called({}),
                        {"inside": {"field": "name", "kind": "scoped_identifier", **_called({})}},
                        {"inside": {"field": "field", "kind": "field_expression", **_called({})}},
                    ]
                },
                {
                    "inside": {
                        "stopBy": {"not": {"any": [{"kind": k} for k in _CHAIN]}},
                        "kind": "arguments",
                        "inside": _builder_call("route", _argument(1, {"pattern": "$PATH"})),
                    }
                },
            ]
        }
    },
    emit=Emit(kind="endpoint", name="{verb} {path}", tokens=(INBOUND_PORT,), path="PATH", verb_capture="VERB"),
    derivation=("verb_table", "path_join"),
    doc_key="axum.route",
    required=("PATH",),
    # The routes a ``.nest($PREFIX, sub)`` prefixes: a router built in place (the second argument), a ``let`` variable
    # or the body of a same-file function.
    prefix=Prefix(
        rules=(
            {
                "rule": {
                    "kind": "call_expression",
                    "nthChild": 2,
                    "inside": {
                        "kind": "arguments",
                        "inside": _builder_call("nest", _argument(1, {"pattern": "$PREFIX"})),
                    },
                }
            },
            {
                "rule": {
                    "kind": "let_declaration",
                    "all": [
                        {"has": {"field": "pattern", "pattern": "$V"}},
                        {
                            "inside": {
                                "stopBy": "end",
                                "kind": "source_file",
                                "has": {
                                    "stopBy": "end",
                                    **_builder_call(
                                        "nest",
                                        _argument(1, {"pattern": "$PREFIX"}),
                                        _argument(2, {"kind": "identifier", "pattern": "$V"}),
                                    ),
                                },
                            }
                        },
                    ],
                }
            },
            {
                "rule": {
                    "kind": "function_item",
                    "all": [
                        {"has": {"field": "name", "pattern": "$F"}},
                        {
                            "inside": {
                                "stopBy": "end",
                                "kind": "source_file",
                                "has": {
                                    "stopBy": "end",
                                    **_builder_call(
                                        "nest",
                                        _argument(1, {"pattern": "$PREFIX"}),
                                        _argument(
                                            2,
                                            {"kind": "call_expression", "has": {"field": "function", "pattern": "$F"}},
                                        ),
                                    ),
                                },
                            }
                        },
                    ],
                }
            },
        ),
    ),
    verb_table=AXUM_VERBS,
)

_DIESEL_BINDING = Binding(path_globs=("*.rs",))
_DIESEL_IMPORT = {
    "inside": {
        "stopBy": "end",
        "kind": "source_file",
        "has": {
            "any": [
                {"kind": "use_declaration", "has": {"regex": r"^(?:::)?diesel(?:::|$)"}},
                {
                    "kind": "extern_crate_declaration",
                    "all": [
                        {"has": {"kind": "identifier", "regex": "^diesel$"}},
                        {"follows": {"kind": "attribute_item", "has": {"kind": "attribute", "regex": "^macro_use$"}}},
                    ],
                },
            ]
        },
    }
}
_DIESEL_TABLE_MACRO = {
    "any": [
        {"has": {"field": "macro", "regex": r"^(?:::)?diesel::table$"}},
        {"all": [{"has": {"field": "macro", "regex": "^table$"}}, _DIESEL_IMPORT]},
    ]
}
_DIESEL_TABLE_NAME = {"kind": "identifier", "precedes": {"kind": "token_tree", "regex": r"^[({]"}}
_DIESEL_COLUMN = {"kind": "identifier", "precedes": {"regex": "^->$"}}
_DIESEL_COLUMNS = tuple(f"C{n}" for n in range(1, 33))


def _diesel_sql_name(capture: str) -> dict[str, Any]:
    return {
        "any": [
            {
                "follows": {
                    "kind": "token_tree",
                    "regex": r"^\[\s*sql_name\s*=",
                    "has": {
                        "kind": "string_literal",
                        "pattern": f"${capture}",
                    },
                }
            },
            {"pattern": f"${capture}"},
        ]
    }


def _diesel_column(position: int, capture: str) -> dict[str, Any]:
    return {
        "any": [
            {
                "has": {
                    "kind": "token_tree",
                    "regex": r"^\{",
                    "has": {
                        "all": [
                            _DIESEL_COLUMN,
                            {"nthChild": {"position": position, "ofRule": _DIESEL_COLUMN}},
                            _diesel_sql_name(capture),
                        ]
                    },
                }
            },
            {"kind": "token_tree"},
        ]
    }


DIESEL_TABLE = FrameworkModel(
    model_id="diesel.table",
    framework="db_rust",
    languages=LANGUAGES,
    binding=_DIESEL_BINDING,
    rule={
        "rule": {
            "kind": "macro_invocation",
            "all": [
                _DIESEL_TABLE_MACRO,
                {
                    "has": {
                        "kind": "token_tree",
                        "all": [
                            {"has": {"all": [_DIESEL_TABLE_NAME, _diesel_sql_name("TABLE")]}},
                            *(_diesel_column(n, c) for n, c in enumerate(_DIESEL_COLUMNS, 1)),
                        ],
                    }
                },
            ],
        }
    },
    emit=Emit(
        kind="table", name="{TABLE}", tokens=(PERSISTENCE, DOMAIN_ENTITY), members=_DIESEL_COLUMNS, declaration="TABLE"
    ),
    doc_key="diesel.table",
)

DIESEL_ENTITY = FrameworkModel(
    model_id="diesel.entity",
    framework="db_rust",
    languages=LANGUAGES,
    binding=_DIESEL_BINDING,
    rule={
        "rule": {
            "kind": "struct_item",
            "all": [
                {"has": {"field": "name", "pattern": "$NAME"}},
                {
                    "follows": {
                        "stopBy": {"not": {"kind": "attribute_item"}},
                        "kind": "attribute_item",
                        "has": {
                            "kind": "attribute",
                            "all": [
                                {"has": {"kind": "identifier", "regex": "^diesel$"}},
                                {
                                    "has": {
                                        "kind": "token_tree",
                                        "has": {
                                            "kind": "identifier",
                                            "regex": "^table_name$",
                                            "precedes": {"regex": "^=$"},
                                        },
                                    }
                                },
                            ],
                        },
                    }
                },
            ],
        }
    },
    emit=Emit(kind="entity", name="{NAME}", tokens=(DOMAIN_ENTITY,), declaration="NAME"),
    doc_key="diesel.entity",
)

_REQWEST_IMPORT = {
    "inside": {
        "stopBy": "end",
        "kind": "source_file",
        "has": {
            "stopBy": "end",
            "kind": "use_declaration",
            "has": {"regex": r"^(?:::)?reqwest(?:::|$)"},
        },
    }
}
_REQWEST_CTOR = {
    "kind": "call_expression",
    "has": {
        "field": "function",
        "any": [
            {"regex": r"^(?:::)?reqwest::(?:blocking::)?Client::(?:new|builder)$"},
            {"all": [{"regex": r"^(?:blocking::)?Client::(?:new|builder)$"}, _REQWEST_IMPORT]},
        ],
    },
}
_REQWEST_INSTANCE = {"any": [_REQWEST_CTOR, {"has": {"stopBy": "end", **_REQWEST_CTOR}}]}
_REQWEST_RECEIVER = {
    "any": [
        _REQWEST_INSTANCE,
        {
            "all": [
                {"kind": "identifier", "pattern": "$R"},
                {
                    "inside": {
                        "stopBy": "end",
                        "kind": "source_file",
                        "has": {
                            "stopBy": "end",
                            "kind": "let_declaration",
                            "all": [
                                {"has": {"field": "pattern", "pattern": "$R"}},
                                {"has": {"field": "value", **_REQWEST_INSTANCE}},
                            ],
                        },
                    }
                },
            ]
        },
    ]
}
_REQWEST_VERBS = {key: value for key, value in AXUM_VERBS.items() if key != "any"}
_REQWEST_VERBS.update((verb, verb) for verb in tuple(_REQWEST_VERBS.values()))


def _reqwest_method(names: str, *, capture: bool = False) -> dict[str, Any]:
    selector: dict[str, Any] = {"field": "field", "regex": names}
    if capture:
        selector["pattern"] = "$METHOD"
    return {
        "has": {
            "field": "function",
            "kind": "field_expression",
            "all": [
                {"has": {"field": "value", **_REQWEST_RECEIVER}},
                {"has": selector},
            ],
        }
    }


REQWEST_CLIENT = FrameworkModel(
    model_id="reqwest.call",
    framework="client",
    languages=LANGUAGES,
    binding=Binding(imports=("reqwest",), path_globs=("*.rs",)),
    rule={
        "rule": {
            "kind": "call_expression",
            "any": [
                {
                    "all": [
                        {
                            "has": {
                                "field": "function",
                                "any": [
                                    {"regex": r"^(?:::)?reqwest::(?:blocking::)?get$", "pattern": "$METHOD"},
                                    {
                                        "all": [
                                            {"regex": r"^(?:blocking::)?get$", "pattern": "$METHOD"},
                                            _REQWEST_IMPORT,
                                        ]
                                    },
                                ],
                            }
                        },
                        _argument(1, {"pattern": "$URL"}),
                    ]
                },
                {
                    "all": [
                        _reqwest_method(_words(verb for verb in _REQWEST_VERBS if verb.islower()), capture=True),
                        _argument(1, {"pattern": "$URL"}),
                    ]
                },
                {
                    "all": [
                        _reqwest_method("^request$"),
                        _argument(
                            1,
                            {
                                "any": [
                                    {"kind": "scoped_identifier", "has": {"field": "name", "pattern": "$METHOD"}},
                                    {"pattern": "$METHOD"},
                                ]
                            },
                        ),
                        _argument(2, {"pattern": "$URL"}),
                    ]
                },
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
    verb_table={
        **_REQWEST_VERBS,
        **{
            name: "GET"
            for name in (
                "reqwest::get",
                "::reqwest::get",
                "reqwest::blocking::get",
                "::reqwest::blocking::get",
                "blocking::get",
            )
        },
    },
    doc_key="reqwest.call",
)


MODELS: tuple[FrameworkModel, ...] = (AXUM_ROUTE, DIESEL_TABLE, DIESEL_ENTITY, REQWEST_CLIENT)

__all__ = ["FRAMEWORK", "LANGUAGES", "MODELS"]
