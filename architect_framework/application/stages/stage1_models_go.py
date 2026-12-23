"""Go endpoint models (P06-69, SPEC_25 S25.65): ``net/http`` (Go 1.22 patterns), Gin, chi, Echo, Fiber.

Each model is data for the engine in ``stage1_bindings``. A file is bound by the import path the code index read
(CodeGraph's Go import node is the path, an aliased import included); a file that imports none of them yields nothing.

- ``net/http``: ``Handle`` / ``HandleFunc`` on the package (``http`` or its import alias) or on a receiver the same file
  declares from ``NewServeMux()`` or with the type ``ServeMux``. A pattern ``[METHOD ][HOST]/[PATH]`` is split once at
  its first space into the method and the rest (host and path kept as written); a pattern without a method answers
  every method (``ANY``). Wildcards (``{id}``, ``{path...}``, ``{$}``) are kept as written.
- Gin, chi, Echo, Fiber: the verb methods of the framework (each its own spelling), the method-argument forms (Gin
  ``Handle``, chi ``Method``, Echo ``Match``, Fiber ``Add``) and ``Any`` / ``All`` / chi ``Handle`` (``ANY``). A route
  needs a path and a handler. The receiver is not checked against a factory: a group is made by a method of another
  receiver (``r.Group(...)``), which a factory name cannot bind; the framework's own verb spelling, its import and the
  same-file prefixes keep the reading to the framework.

Prefixes join within one file only: ``g := x.Group(P)`` (two group levels), ``x.Group(P).GET(...)`` chained in place,
chi and Fiber ``Route(P, func(r ...) {...})`` (the routes inside the function), chi ``Mount(P, sub)`` of a router
variable or of a same-file function call ``Mount(P, routes())``. A group passed in as a parameter is not joined.
"""

from __future__ import annotations

from typing import Any

from .stage1_models import Binding, Emit, FrameworkModel, Prefix
from .stage1_parsers_base import DOMAIN_ENTITY, INBOUND_PORT, OUTBOUND_CALL, PERSISTENCE

FRAMEWORK = "web_go"
LANGUAGES = frozenset({"go"})

_METHODS = ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "CONNECT", "OPTIONS", "TRACE")
# ``net/http`` method constants (``http.MethodGet``) and the method strings, as a method argument spells them.
_METHOD_ARGUMENTS = {
    **{m: m for m in _METHODS},
    **{f"http.Method{m.capitalize()}": m for m in _METHODS},
}
GIN_VERBS = {
    **_METHOD_ARGUMENTS,
    "Any": "ANY",
}
CHI_VERBS = {
    **_METHOD_ARGUMENTS,
    **{m.capitalize(): m for m in _METHODS},
    "Handle": "ANY",
    "HandleFunc": "ANY",
}
ECHO_VERBS = {**_METHOD_ARGUMENTS, "Any": "ANY"}
FIBER_VERBS = {
    **_METHOD_ARGUMENTS,
    **{f"fiber.Method{m.capitalize()}": m for m in _METHODS},
    **{m.capitalize(): m for m in _METHODS},
    "All": "ANY",
}


def _words(words: Any) -> str:
    return "^(" + "|".join(sorted(words)) + ")$"


def _argument(n: int, capture: str = "_") -> dict[str, Any]:
    """The call's ``n``-th argument (captured as ``$capture``; ``_`` captures nothing)."""
    return {"has": {"field": "arguments", "has": {"nthChild": n, "pattern": f"${capture}"}}}


def _method(name: str, capture: str = "") -> dict[str, Any]:
    """The call's function is ``$R.<name>``; ``name`` is a regex over the method, captured as ``$capture`` if given."""
    field: dict[str, Any] = {"field": "field", "regex": name}
    if capture:
        field["pattern"] = f"${capture}"
    return {
        "has": {
            "field": "function",
            "kind": "selector_expression",
            "all": [{"has": {"field": "operand", "pattern": "$R"}}, {"has": field}],
        }
    }


def _call(*rules: dict[str, Any]) -> dict[str, Any]:
    return {"kind": "call_expression", "all": list(rules)}


def _route(names: Any, verb_arguments: str = "", element_methods: str = "") -> dict[str, Any]:
    """A route call: ``$R.<verb>($PATH, handler)`` for the method ``names``; ``$R.<verb_arguments>($VERB, $PATH,
    handler)`` with the method as the first argument; ``$R.<element_methods>([]string{...}, $PATH, handler)`` matched
    once per element of the method list."""
    forms: list[dict[str, Any]] = [_call(_method(_words(names), "VERB"), _argument(1, "PATH"), _argument(2))]
    if verb_arguments:
        # A method list (Fiber v3 ``Add([]string{...}, ...)``) is read per element below, not as one verb.
        verb = {
            "has": {
                "field": "arguments",
                "has": {"nthChild": 1, "pattern": "$VERB", "not": {"kind": "composite_literal"}},
            }
        }
        forms.append(_call(_method(verb_arguments), verb, _argument(2, "PATH"), _argument(3)))
    if element_methods:
        forms.append(
            {
                "kind": "literal_element",
                "has": {"pattern": "$VERB"},
                "inside": {
                    "kind": "literal_value",
                    "inside": {
                        "kind": "composite_literal",
                        "inside": {
                            "kind": "argument_list",
                            "inside": _call(_method(element_methods), _argument(1), _argument(2, "PATH"), _argument(3)),
                        },
                    },
                },
            }
        )
    return {"rule": {"any": forms}}


def _declares(name: str, value: dict[str, Any]) -> dict[str, Any]:
    """``<name> := <value>`` or ``var <name> = <value>`` (``var <name> T = <value>`` too)."""
    return {
        "any": [
            {
                "kind": "short_var_declaration",
                "all": [
                    {"has": {"field": "left", "has": {"pattern": f"${name}"}}},
                    {"has": {"field": "right", "has": value}},
                ],
            },
            {
                "kind": "var_spec",
                "all": [{"has": {"field": "name", "pattern": f"${name}"}}, {"has": {"field": "value", "has": value}}],
            },
        ]
    }


def _group(parent: str, prefix: str) -> dict[str, Any]:
    """A call ``$<parent>.Group(<prefix>, ...)`` (``prefix`` empty: any first argument)."""
    selector: list[dict[str, Any]] = [{"has": {"field": "field", "regex": "^Group$"}}]
    if parent:
        selector.append({"has": {"field": "operand", "pattern": f"${parent}"}})
    rules: list[dict[str, Any]] = [{"has": {"field": "function", "kind": "selector_expression", "all": selector}}]
    if prefix:
        rules.append(_argument(1, prefix))
    return {"kind": "call_expression", "all": rules}


# The groups of a receiver ``$G``, outermost first: the group its own group was made from (declared before it), then
# its own ``Group`` prefix; a ``x.Group(P)`` call is itself the receiver of a route chained on it.
_GROUP_RULES: tuple[dict[str, Any], ...] = (
    {
        "rule": {
            "all": [
                _declares("V", _group("", "PREFIX")),
                {
                    "inside": {
                        "stopBy": "end",
                        "kind": "source_file",
                        "has": {"stopBy": "end", **_declares("G", _group("V", ""))},
                    }
                },
            ]
        }
    },
    {"rule": _declares("G", _group("", "PREFIX"))},
    {"rule": {"pattern": "$G", **_group("", "PREFIX")}},
)
# ``Route(P, func(r ...) {...})``: the routes inside the function.
_ROUTE_BLOCK: dict[str, Any] = {
    "rule": _call(
        _method("^Route$"),
        _argument(1, "PREFIX"),
        {"has": {"field": "arguments", "has": {"nthChild": 2, "kind": "func_literal"}}},
    )
}


def _model(
    model_id: str,
    imports: tuple[str, ...],
    rule: dict[str, Any],
    verbs: dict[str, str],
    prefix_rules: tuple[dict[str, Any], ...],
) -> FrameworkModel:
    return FrameworkModel(
        model_id=model_id,
        framework=FRAMEWORK,
        languages=LANGUAGES,
        binding=Binding(imports=imports),
        rule=rule,
        emit=Emit(kind="endpoint", name="{verb} {path}", tokens=(INBOUND_PORT,), path="PATH", verb_capture="VERB"),
        derivation=("verb_table", "path_join"),
        doc_key=model_id,
        required=("PATH",),
        receiver="R",
        prefix=Prefix(rules=prefix_rules, receiver="G"),
        verb_table=verbs,
    )


# --- net/http ------------------------------------------------------------------------------------------------------
_NET_HTTP = "net/http"
# The receiver ``$R`` is ``http``, an import alias of ``net/http``, or a name the file declares from ``NewServeMux()``
# or with the type ``ServeMux`` (a parameter or a ``var``).
_SERVE_MUX = {
    "any": [
        {"has": {"field": "function", "has": {"field": "operand", "regex": "^http$"}}},
        {
            "inside": {
                "stopBy": "end",
                "kind": "source_file",
                "has": {
                    "stopBy": "end",
                    "any": [
                        {
                            "kind": "import_spec",
                            "all": [
                                {"has": {"field": "name", "pattern": "$R"}},
                                {"has": {"field": "path", "regex": '^"net/http"$'}},
                            ],
                        },
                        _declares("R", {"kind": "call_expression", "regex": "^([A-Za-z_]\\w*\\.)?NewServeMux\\("}),
                        {
                            "any": [{"kind": "parameter_declaration"}, {"kind": "var_spec"}],
                            "all": [
                                {"has": {"field": "name", "pattern": "$R"}},
                                {"has": {"field": "type", "regex": "^\\*?([A-Za-z_]\\w*\\.)?ServeMux$"}},
                            ],
                        },
                    ],
                },
            }
        },
    ]
}


def _handle(method: bool) -> dict[str, Any]:
    """``Handle`` / ``HandleFunc`` on a ``ServeMux`` receiver with a pattern that names a method or does not."""
    pattern = {"regex": '^["`][A-Z]+[ \\t]'}
    return {
        "rule": _call(
            _method("^(Handle|HandleFunc)$"),
            {
                "has": {
                    "field": "arguments",
                    "has": {"nthChild": 1, "pattern": "$PATTERN", **(pattern if method else {"not": pattern})},
                }
            },
            _argument(2),
            _SERVE_MUX,
        )
    }


NETHTTP_MUX = FrameworkModel(
    model_id="nethttp.mux",
    framework=FRAMEWORK,
    languages=LANGUAGES,
    binding=Binding(imports=(_NET_HTTP,)),
    rule=_handle(method=False),
    emit=Emit(kind="endpoint", name="{verb} {path}", tokens=(INBOUND_PORT,), path="PATTERN", verb="ANY"),
    doc_key="nethttp.mux",
    required=("PATTERN",),
)

NETHTTP_MUX_METHOD = FrameworkModel(
    model_id="nethttp.mux_method",
    framework=FRAMEWORK,
    languages=LANGUAGES,
    binding=Binding(imports=(_NET_HTTP,)),
    rule=_handle(method=True),
    emit=Emit(kind="endpoint", name="{verb} {path}", tokens=(INBOUND_PORT,), path="ROUTE", verb_capture="METHOD"),
    derivation=("pattern_split",),
    doc_key="nethttp.mux",
    required=("PATTERN",),
    split=("PATTERN", " ", ("METHOD", "ROUTE")),
)

# --- Gin, chi, Echo, Fiber -----------------------------------------------------------------------------------------
GIN_ROUTE = _model(
    "gin.route",
    ("github.com/gin-gonic/gin",),
    _route(("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "Any"), verb_arguments="^Handle$"),
    GIN_VERBS,
    _GROUP_RULES,
)

# chi ``Mount(P, sub)``: the routes of the router variable ``sub``, or the routes inside the same-file function
# ``routes`` of ``Mount(P, routes())``.
_CHI_MOUNT: tuple[dict[str, Any], ...] = (
    {
        "rule": _call(
            _method("^Mount$"),
            _argument(1, "PREFIX"),
            {"has": {"field": "arguments", "has": {"nthChild": 2, "kind": "identifier", "pattern": "$G"}}},
        )
    },
    {
        "rule": {
            "kind": "function_declaration",
            "all": [
                {"has": {"field": "name", "pattern": "$F"}},
                {
                    "inside": {
                        "stopBy": "end",
                        "kind": "source_file",
                        "has": {
                            "stopBy": "end",
                            **_call(
                                _method("^Mount$"),
                                _argument(1, "PREFIX"),
                                {
                                    "has": {
                                        "field": "arguments",
                                        "has": {
                                            "nthChild": 2,
                                            "kind": "call_expression",
                                            "has": {"field": "function", "pattern": "$F"},
                                        },
                                    }
                                },
                            ),
                        },
                    }
                },
            ],
        }
    },
)
_CHI_ROUTE_RULE = _route(
    ("Get", "Post", "Put", "Patch", "Delete", "Head", "Options", "Connect", "Trace", "Handle", "HandleFunc"),
    verb_arguments="^(Method|MethodFunc)$",
)
# ``http.Handle(...)`` on the ``net/http`` package is not a chi route.
_CHI_ROUTE_RULE["constraints"] = {"R": {"not": {"regex": "^http$"}}}
CHI_ROUTE = _model(
    "chi.route",
    ("github.com/go-chi/chi",),
    _CHI_ROUTE_RULE,
    CHI_VERBS,
    (_ROUTE_BLOCK, *_CHI_MOUNT),
)

ECHO_ROUTE = _model(
    "echo.route",
    ("github.com/labstack/echo",),
    _route(
        ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "CONNECT", "TRACE", "Any"),
        element_methods="^Match$",
    ),
    ECHO_VERBS,
    _GROUP_RULES,
)

FIBER_ROUTE = _model(
    "fiber.route",
    ("github.com/gofiber/fiber/v2", "github.com/gofiber/fiber/v3"),
    _route(
        ("Get", "Post", "Put", "Patch", "Delete", "Head", "Options", "Connect", "Trace", "All"),
        verb_arguments="^Add$",
        element_methods="^Add$",
    ),
    FIBER_VERBS,
    (*_GROUP_RULES, _ROUTE_BLOCK),
)

_GORM_MODEL = {"kind": "qualified_type", "regex": r"^gorm\.Model$", "pattern": "$EMBEDDED"}
_GORM_STRUCT = {
    "has": {
        "kind": "struct_type",
        "has": {
            "kind": "field_declaration_list",
            "has": {
                "kind": "field_declaration",
                "all": [
                    {"not": {"has": {"field": "name", "regex": "."}}},
                    {"has": {"field": "type", **_GORM_MODEL}},
                ],
            },
        },
    }
}
_GORM_RECEIVER = {
    "has": {
        "field": "receiver",
        "has": {
            "kind": "parameter_declaration",
            "has": {
                "field": "type",
                "any": [
                    {"kind": "type_identifier", "pattern": "$NAME"},
                    {"kind": "pointer_type", "has": {"kind": "type_identifier", "pattern": "$NAME"}},
                ],
            },
        },
    }
}
_GORM_OVERRIDE = {
    "inside": {
        "stopBy": "end",
        "kind": "source_file",
        "has": {
            "kind": "method_declaration",
            "all": [
                {"has": {"field": "name", "regex": "^TableName$"}},
                _GORM_RECEIVER,
                {"has": {"field": "result", "regex": "^string$"}},
                {
                    "has": {
                        "field": "body",
                        "has": {
                            "kind": "statement_list",
                            "has": {
                                "kind": "return_statement",
                                "nthChild": 1,
                                "not": {"precedes": {"not": {"kind": "comment"}}},
                                "has": {"kind": "expression_list", "has": {"nthChild": 1, "pattern": "$TABLE"}},
                            },
                        },
                    }
                },
            ],
        },
    }
}
_GORM_OPEN = _call({"has": {"field": "function", "regex": r"^gorm\.Open$"}})
_GORM_DB = {
    "any": [
        {
            "kind": "parameter_declaration",
            "all": [
                {"has": {"field": "name", "pattern": "$DB"}},
                {"has": {"field": "type", "regex": r"^\*?gorm\.DB$"}},
            ],
        },
        _declares("DB", _GORM_OPEN),
    ]
}
_GORM_MIGRATE = {
    "inside": {
        "stopBy": "end",
        "kind": "source_file",
        "has": {
            "stopBy": "end",
            "kind": "call_expression",
            "all": [
                {
                    "has": {
                        "field": "function",
                        "kind": "selector_expression",
                        "all": [
                            {"has": {"field": "operand", "pattern": "$DB"}},
                            {"has": {"field": "field", "regex": "^AutoMigrate$"}},
                        ],
                    }
                },
                {
                    "has": {
                        "field": "arguments",
                        "has": {
                            "stopBy": "end",
                            "kind": "composite_literal",
                            "has": {
                                "field": "type",
                                "pattern": "$NAME",
                            },
                        },
                    }
                },
                {
                    "inside": {
                        "stopBy": "end",
                        "any": [{"kind": "function_declaration"}, {"kind": "method_declaration"}],
                        "has": {"stopBy": "end", **_GORM_DB},
                    }
                },
            ],
        },
    }
}

_GORM_FIELD = {"kind": "field_declaration", "has": {"field": "name", "kind": "field_identifier", "regex": r"^\p{Lu}"}}
_GORM_TAG_COLUMN = r'^(?:[\w-]+:"[^"]*"\s+)*gorm:"(?:[^";]*;)*column:([^";]+)(?:;[^"]*)?"(?:\s+.*)?$'
_GORM_SLOTS = range(1, 33)
_GORM_EMBEDDED_COLUMNS = ("ID", "CreatedAt", "UpdatedAt", "DeletedAt")
_GORM_COLUMNS = (*_GORM_EMBEDDED_COLUMNS, *(f"{kind}{n}" for n in _GORM_SLOTS for kind in ("C", "TAG_NAME")))


def _gorm_column(position: int) -> dict[str, Any]:
    return {
        "has": {
            "kind": "struct_type",
            "has": {
                "kind": "field_declaration_list",
                "has": {
                    "all": [
                        _GORM_FIELD,
                        {"nthChild": {"position": position, "ofRule": _GORM_FIELD}},
                        {
                            "any": [
                                {
                                    "has": {
                                        "field": "tag",
                                        "has": {
                                            "kind": "raw_string_literal_content",
                                            "regex": _GORM_TAG_COLUMN,
                                            "pattern": f"$TAG{position}",
                                        },
                                    }
                                },
                                {"has": {"field": "name", "regex": r"^\p{Lu}", "pattern": f"$C{position}"}},
                            ]
                        },
                        {"not": {"has": {"field": "tag", "regex": r'\bgorm:"-(?:;[^"]*)?"'}}},
                    ],
                },
            },
        }
    }


_GORM_MEMBER_TRANSFORMS = {
    **{
        col: {"replace": {"source": "$EMBEDDED", "replace": r"^gorm\.Model$", "by": col}}
        for col in _GORM_EMBEDDED_COLUMNS
    },
    **{
        f"TAG_NAME{n}": {"replace": {"source": f"$TAG{n}", "replace": _GORM_TAG_COLUMN, "by": "$1"}}
        for n in _GORM_SLOTS
    },
}


def _gorm_model(model_id: str, explicit: bool, emit: Emit) -> FrameworkModel:
    root = "type_spec"

    def optional(rule: dict[str, Any]) -> dict[str, Any]:
        return {"any": [rule, {"kind": root}]}

    persistence = (
        _GORM_OVERRIDE
        if explicit
        else {
            "all": [{"not": _GORM_OVERRIDE}, {"any": [_GORM_STRUCT, _GORM_MIGRATE]}],
        }
    )
    return FrameworkModel(
        model_id=model_id,
        framework="db_go",
        languages=LANGUAGES,
        binding=Binding(imports=("gorm.io/gorm",)),
        rule={
            "rule": {
                "kind": root,
                "all": [
                    {"has": {"field": "name", "pattern": "$NAME"}},
                    {"has": {"field": "type", "kind": "struct_type"}},
                    persistence,
                    optional(_GORM_STRUCT),
                    *(optional(_gorm_column(n)) for n in _GORM_SLOTS),
                ],
            },
            "transform": _GORM_MEMBER_TRANSFORMS,
        },
        emit=emit,
        doc_key="gorm.table_name" if explicit else "gorm.model",
        required=("TABLE",) if emit.kind == "table" else (),
    )


_NET_CLIENT_VERBS = {"Get": "GET", "Head": "HEAD", "Post": "POST", "PostForm": "POST", **_METHOD_ARGUMENTS}
_NET_CLIENT_TYPE = r"^\*?http\.Client$"
_NET_CLIENT_VALUE = {
    "any": [
        {"kind": "composite_literal", "has": {"field": "type", "regex": _NET_CLIENT_TYPE}},
        {
            "kind": "unary_expression",
            "has": {
                "kind": "composite_literal",
                "has": {"field": "type", "regex": _NET_CLIENT_TYPE},
            },
        },
    ]
}
_NET_CLIENT_DECLARATION = {
    "any": [
        _declares("R", _NET_CLIENT_VALUE),
        {
            "any": [{"kind": "parameter_declaration"}, {"kind": "var_spec"}],
            "all": [
                {"has": {"field": "name", "pattern": "$R"}},
                {"has": {"field": "type", "regex": _NET_CLIENT_TYPE}},
            ],
        },
    ]
}


def _net_client_receiver(*rules: dict[str, Any]) -> dict[str, Any]:
    return {"has": {"field": "function", "has": {"field": "operand", "any": list(rules)}}}


_NET_PACKAGE = {
    "any": [
        {"regex": "^http$"},
        {
            "all": [
                {"kind": "identifier", "pattern": "$R"},
                {
                    "inside": {
                        "stopBy": "end",
                        "kind": "source_file",
                        "has": {
                            "stopBy": "end",
                            "kind": "import_spec",
                            "all": [
                                {"has": {"field": "name", "pattern": "$R"}},
                                {"has": {"field": "path", "regex": r"^[\x22\x60]net/http[\x22\x60]$"}},
                            ],
                        },
                    }
                },
            ]
        },
    ]
}
_NET_RECEIVER = _net_client_receiver(
    _NET_PACKAGE,
    {"regex": r"^http\.DefaultClient$"},
    {
        "inside": {
            "stopBy": "end",
            "kind": "source_file",
            "has": {
                "stopBy": "end",
                **_NET_CLIENT_DECLARATION,
            },
        }
    },
)

NET_HTTP_CLIENT = FrameworkModel(
    model_id="nethttp.client",
    framework="client",
    languages=LANGUAGES,
    binding=Binding(imports=("net/http",)),
    rule={
        "rule": {
            "any": [
                _call(_method("^(?:Get|Head|Post|PostForm)$", "METHOD"), _NET_RECEIVER, _argument(1, "URL")),
                _call(
                    _method("^NewRequest$"),
                    _net_client_receiver(_NET_PACKAGE),
                    _argument(1, "METHOD"),
                    _argument(2, "URL"),
                ),
                _call(
                    _method("^NewRequestWithContext$"),
                    _net_client_receiver(_NET_PACKAGE),
                    _argument(2, "METHOD"),
                    _argument(3, "URL"),
                ),
            ]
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
    verb_table=_NET_CLIENT_VERBS,
    doc_key="nethttp.client",
)


MODELS: tuple[FrameworkModel, ...] = (
    NETHTTP_MUX,
    NETHTTP_MUX_METHOD,
    GIN_ROUTE,
    CHI_ROUTE,
    ECHO_ROUTE,
    FIBER_ROUTE,
    NET_HTTP_CLIENT,
    _gorm_model(
        "gorm.table_name",
        True,
        Emit(
            kind="table",
            name="{TABLE}",
            tokens=(PERSISTENCE, DOMAIN_ENTITY),
            declaration="NAME",
            members=_GORM_COLUMNS,
        ),
    ),
    _gorm_model(
        "gorm.model",
        False,
        Emit(
            kind="entity",
            name="{NAME}",
            tokens=(DOMAIN_ENTITY,),
            declaration="NAME",
            members=_GORM_COLUMNS,
        ),
    ),
    _gorm_model(
        "gorm.snake_case_table",
        False,
        Emit(
            kind="table",
            name="{NAME}",
            tokens=(PERSISTENCE,),
            declaration="NAME",
            members=_GORM_COLUMNS,
        ),
    ),
)

__all__ = ["FRAMEWORK", "LANGUAGES", "MODELS"]
