"""PHP endpoint models (P06-69, SPEC_25 S25.65): Laravel routes and resources, WordPress ``register_rest_route``.

Each model is data for the engine in ``stage1_bindings``.

- Laravel route files are bound by their documented path. ``routes/api.php`` is served under ``/api`` and every other
  ``routes/**.php`` file without it; the facade import does not bind, because ``routes/api.php`` imports the facade
  too and would be read once more without its prefix (a file binding has no path exclusion). ``bootstrap/app.php``
  and ``RouteServiceProvider`` are never read.
- ``Route::get`` .. ``Route::options``, ``Route::any`` (``ANY``), a verb chained on ``Route::`` (``Route::middleware(
  ...)->get(...)``) and ``Route::match([...], P, ...)`` (one item per method). ``prefix(P)`` in the chain before
  ``group(...)`` or before the verb is a same-file prefix.
- ``Route::resource`` / ``Route::apiResource`` is one ``RESOURCE /<name>`` item whose ``members`` are the documented
  action names, in the documented order: nothing is singularised. ``->only([...])`` keeps the listed actions in that
  order. ``->except([...])``, an options array and a nested name (``photos.comments``: its parameters need the
  singular) are undecided: the full action list stays as candidates.
- WordPress ``register_rest_route(NS, ROUTE, args)`` (bound by the call) is one item per method of ``'methods'``: a
  string (``'GET, POST'``), an array of strings or a ``WP_REST_Server`` constant; without ``'methods'`` it answers
  GET. The route is ``/wp-json/NS/ROUTE`` (the route regex as written). Any other ``'methods'`` value is undecided.
"""

from __future__ import annotations

from typing import Any

from .stage1_models import Binding, Emit, FrameworkModel, Prefix
from .stage1_parsers_base import AUTHORIZATION, DOMAIN_ENTITY, INBOUND_PORT, OUTBOUND_CALL, PERSISTENCE

FRAMEWORK = "web_php"
LANGUAGES = frozenset({"php"})

_LARAVEL_METHODS = ("get", "post", "put", "patch", "delete", "options")
LARAVEL_VERBS = {
    **{m: m.upper() for m in _LARAVEL_METHODS},
    **{m.upper(): m.upper() for m in _LARAVEL_METHODS},
    "head": "HEAD",
    "HEAD": "HEAD",
    "any": "ANY",
}
# The documented resource actions, in the documented order.
RESOURCE_ACTIONS = ("index", "create", "store", "show", "edit", "update", "destroy")
API_RESOURCE_ACTIONS = ("index", "store", "show", "update", "destroy")
# ``WP_REST_Server`` constants -> the methods they stand for.
WP_REST_SERVER = {
    "READABLE": ("GET",),
    "CREATABLE": ("POST",),
    "EDITABLE": ("POST", "PUT", "PATCH"),
    "DELETABLE": ("DELETE",),
    "ALLMETHODS": ("GET", "POST", "PUT", "PATCH", "DELETE"),
}
WP_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")

# Every ``routes/**.php`` file but ``routes/api.php`` (``fnmatch``: ``[!x]`` is one character other than ``x``).
_WEB_SHAPES = ("routes/[!a]*.php", "routes/a[!p]*.php", "routes/ap[!i]*.php", "routes/api?*.php")
_WEB_GLOBS = tuple(lead + shape for shape in _WEB_SHAPES for lead in ("", "*/"))
_API_GLOBS = ("routes/api.php", "*/routes/api.php")


def _words(words: Any) -> str:
    return "^(" + "|".join(sorted(words)) + ")$"


def _argument(n: int, capture: str = "_") -> dict[str, Any]:
    return {
        "has": {"field": "arguments", "has": {"kind": "argument", "nthChild": n, "has": {"pattern": f"${capture}"}}}
    }


def _facade(name: str, *rules: dict[str, Any]) -> dict[str, Any]:
    """A call ``Route::<name>(...)`` (``name`` a regex)."""
    return {
        "kind": "scoped_call_expression",
        "all": [
            {"has": {"field": "scope", "regex": "^\\\\?Route$"}},
            {"has": {"field": "name", "regex": name}},
            *rules,
        ],
    }


def _chained(name: str, *rules: dict[str, Any]) -> dict[str, Any]:
    """A call ``->name(...)`` chained on ``Route::...``."""
    return {
        "kind": "member_call_expression",
        "all": [
            {"has": {"field": "object", "regex": "^\\\\?Route::"}},
            {"has": {"field": "name", "regex": name}},
            *rules,
        ],
    }


def _in_chain(call: dict[str, Any]) -> dict[str, Any]:
    """``call`` is in the ``Route::...->...`` chain that the matched node is chained on."""
    return {"has": {"field": "object", "any": [call, {"has": {"stopBy": "end", **call}}]}}


# ``prefix(P)`` in the chain of a ``->group(...)`` or of a chained verb: the routes the call encloses.
_LARAVEL_PREFIX = Prefix(
    rules=(
        {
            "rule": {
                "kind": "member_call_expression",
                "all": [
                    {"has": {"field": "object", "regex": "^\\\\?Route::"}},
                    _in_chain(
                        {
                            "any": [
                                _facade("^prefix$", _argument(1, "PREFIX")),
                                {
                                    "kind": "member_call_expression",
                                    "all": [{"has": {"field": "name", "regex": "^prefix$"}}, _argument(1, "PREFIX")],
                                },
                            ]
                        }
                    ),
                ],
            }
        },
    ),
)

_VERB_NAMES = (*_LARAVEL_METHODS, "any")
_LARAVEL_ROUTE_RULE = {
    "rule": {
        "any": [
            # Route::get($PATH, action)
            _facade(
                _words(_VERB_NAMES), {"has": {"field": "name", "pattern": "$VERB"}}, _argument(1, "PATH"), _argument(2)
            ),
            # Route::middleware(...)->get($PATH, action): the verb name, so that the chain's prefix encloses it.
            {
                "kind": "name",
                "regex": _words(_VERB_NAMES),
                "pattern": "$VERB",
                "inside": {"field": "name", **_chained(_words(_VERB_NAMES), _argument(1, "PATH"), _argument(2))},
            },
            # Route::match([...], $PATH, action): one match per method
            {
                "kind": "array_element_initializer",
                "has": {"pattern": "$VERB"},
                "inside": {
                    "kind": "array_creation_expression",
                    "inside": {
                        "kind": "argument",
                        "nthChild": 1,
                        "inside": {
                            "kind": "arguments",
                            "inside": {
                                "any": [
                                    _facade("^match$", _argument(2, "PATH"), _argument(3)),
                                    _chained("^match$", _argument(2, "PATH"), _argument(3)),
                                ]
                            },
                        },
                    },
                },
            },
        ]
    }
}


def _laravel_route(model_id: str, globs: tuple[str, ...], name: str) -> FrameworkModel:
    return FrameworkModel(
        model_id=model_id,
        framework=FRAMEWORK,
        languages=LANGUAGES,
        binding=Binding(path_globs=globs),
        rule=_LARAVEL_ROUTE_RULE,
        emit=Emit(kind="endpoint", name=name, tokens=(INBOUND_PORT,), path="PATH", verb_capture="VERB"),
        derivation=("verb_table", "path_join"),
        doc_key="laravel.route",
        required=("PATH",),
        prefix=_LARAVEL_PREFIX,
        verb_table=LARAVEL_VERBS,
    )


def _optional(rule: dict[str, Any], kind: str) -> dict[str, Any]:
    """``rule`` when it holds (its captures are taken), otherwise any node of ``kind``."""
    return {"any": [rule, {"kind": kind}]}


def _chain_call(name: str, capture: str) -> dict[str, Any]:
    """The matched call is the object of a chain that calls ``->name($capture)``."""
    return {
        "inside": {
            "stopBy": {"not": {"kind": "member_call_expression"}},
            "kind": "member_call_expression",
            "all": [{"has": {"field": "name", "regex": f"^{name}$"}}, _argument(1, capture)],
        }
    }


_ACTION_CAPTURES = tuple(f"A_{a.upper()}" for a in RESOURCE_ACTIONS)
# A name with a dot is a nested resource: its parameter names need the singular, so the item is undecided.
_NESTED = _optional(
    {"has": {"field": "arguments", "pattern": "$NESTED", "has": {"kind": "argument", "nthChild": 1, "regex": "\\."}}},
    "scoped_call_expression",
)
# An options array (third argument) is not read.
_OPTIONS = _optional(_argument(3, "OPTIONS"), "scoped_call_expression")


def _resource_rule(function: str, only: bool) -> dict[str, Any]:
    rules: list[dict[str, Any]] = [
        _facade(function, _argument(1, "NAME"), _argument(2)),
        _NESTED,
        _OPTIONS,
    ]
    if only:
        rules.append(_chain_call("only", "_"))
        # each documented action the ``only`` list names, captured in the documented order
        for action, capture in zip(RESOURCE_ACTIONS, _ACTION_CAPTURES):
            element = {
                "any": [{"kind": "string"}, {"kind": "encapsed_string"}],
                "regex": f"^['\"]{action}['\"]$",
                "pattern": f"${capture}",
            }
            rules.append(
                _optional(
                    {
                        "inside": {
                            "stopBy": {"not": {"kind": "member_call_expression"}},
                            "kind": "member_call_expression",
                            "all": [
                                {"has": {"field": "name", "regex": "^only$"}},
                                {"has": {"field": "arguments", "has": {"stopBy": "end", **element}}},
                            ],
                        }
                    },
                    "scoped_call_expression",
                )
            )
    else:
        rules.append({"not": _chain_call("only", "_")})
        rules.append(_optional(_chain_call("except", "EXCEPT"), "scoped_call_expression"))
    return {"rule": {"all": rules}}


def _laravel_resource(
    model_id: str, globs: tuple[str, ...], name: str, function: str, actions: tuple[str, ...] | None
) -> FrameworkModel:
    """A resource model: ``actions`` are its documented actions, or ``None`` for the ``only`` form (the listed ones)."""
    captures = _ACTION_CAPTURES if actions is None else tuple(f"A_{a.upper()}" for a in actions)
    defaults = {"NESTED": "", "OPTIONS": ""}
    required = ["NAME", "NESTED", "OPTIONS"]
    if actions is not None:
        defaults.update({"EXCEPT": "", **{c: a for c, a in zip(captures, actions)}})
        required.append("EXCEPT")
    return FrameworkModel(
        model_id=model_id,
        framework=FRAMEWORK,
        languages=LANGUAGES,
        binding=Binding(path_globs=globs),
        rule=_resource_rule(function, only=actions is None),
        emit=Emit(kind="endpoint", name=name, tokens=(INBOUND_PORT,), path="NAME", members=captures),
        derivation=("path_join", "documented_default"),
        doc_key="laravel.resource",
        required=tuple(required),
        prefix=_LARAVEL_PREFIX,
        defaults=defaults,
    )


LARAVEL_ROUTE = _laravel_route("laravel.route", _WEB_GLOBS, "{verb} {path}")
LARAVEL_API_ROUTE = _laravel_route("laravel.api_route", _API_GLOBS, "{verb} /api{path}")
LARAVEL_RESOURCE = _laravel_resource("laravel.resource", _WEB_GLOBS, "RESOURCE {path}", "^resource$", RESOURCE_ACTIONS)
LARAVEL_API_RESOURCE = _laravel_resource(
    "laravel.api_resource", _WEB_GLOBS, "RESOURCE {path}", "^apiResource$", API_RESOURCE_ACTIONS
)
LARAVEL_RESOURCE_ONLY = _laravel_resource(
    "laravel.resource_only", _WEB_GLOBS, "RESOURCE {path}", "^(resource|apiResource)$", None
)
LARAVEL_API_FILE_RESOURCE = _laravel_resource(
    "laravel.api_file.resource", _API_GLOBS, "RESOURCE /api{path}", "^resource$", RESOURCE_ACTIONS
)
LARAVEL_API_FILE_API_RESOURCE = _laravel_resource(
    "laravel.api_file.api_resource", _API_GLOBS, "RESOURCE /api{path}", "^apiResource$", API_RESOURCE_ACTIONS
)
LARAVEL_API_FILE_RESOURCE_ONLY = _laravel_resource(
    "laravel.api_file.resource_only", _API_GLOBS, "RESOURCE /api{path}", "^(resource|apiResource)$", None
)

# --- WordPress -----------------------------------------------------------------------------------------------------
_REGISTER = {"kind": "function_call_expression", "has": {"field": "function", "regex": "^\\\\?register_rest_route$"}}


_METHODS_KEY = {"has": {"nthChild": 1, "kind": "string", "regex": "^['\"]methods['\"]$"}}


def _methods_entry(value: dict[str, Any] | None = None) -> dict[str, Any]:
    """An array entry ``'methods' => <value>`` (any value when ``value`` is ``None``) anywhere in the third argument."""
    rules: list[dict[str, Any]] = [_METHODS_KEY]
    if value is not None:
        rules.append({"has": {"nthChild": 2, **value}})
    return {"has": {"stopBy": "end", "kind": "array_element_initializer", "all": rules}}


def _wp_methods(verb: str) -> dict[str, Any]:
    """The third argument of ``register_rest_route`` lists ``verb``, or names no method and ``verb`` is GET."""
    word = f"(?i)(^|[^A-Za-z]){verb}([^A-Za-z]|$)"
    constants = [c for c, methods in WP_REST_SERVER.items() if verb in methods]
    lists = {
        "any": [
            {"kind": "encapsed_string", "regex": word},
            {"kind": "string", "regex": word},
            {"kind": "array_creation_expression", "has": {"stopBy": "end", "kind": "string", "regex": word}},
            {"kind": "class_constant_access_expression", "regex": f"^\\\\?WP_REST_Server::({'|'.join(constants)})$"},
        ]
    }
    third = {"kind": "argument", "nthChild": 3}
    forms: list[dict[str, Any]] = [{"has": {"field": "arguments", "has": {**third, **_methods_entry(lists)}}}]
    if verb == "GET":
        forms.append({"has": {"field": "arguments", "has": {**third, "not": _methods_entry()}}})
    return {"any": forms}


def _route_argument(call: dict[str, Any]) -> dict[str, Any]:
    """The route (second argument) of a ``register_rest_route`` call that meets ``call``."""
    return {
        "rule": {
            "kind": "argument",
            "nthChild": 2,
            "has": {"pattern": "$ROUTE"},
            "inside": {"kind": "arguments", "inside": {**_REGISTER, "all": [call]}},
        }
    }


# The namespace (first argument) of the call that encloses the route argument.
_WP_NAMESPACE = Prefix(rules=({"rule": {**_REGISTER, "all": [_argument(1, "PREFIX")]}},))


def _wordpress(verb: str) -> FrameworkModel:
    return FrameworkModel(
        model_id=f"wordpress.rest_route.{verb.lower()}",
        framework=FRAMEWORK,
        languages=LANGUAGES,
        binding=Binding(global_functions=("register_rest_route",)),
        rule=_route_argument(_wp_methods(verb)),
        emit=Emit(kind="endpoint", name="{verb} /wp-json{path}", tokens=(INBOUND_PORT,), path="ROUTE", verb=verb),
        derivation=("path_join",),
        doc_key="wordpress.rest_route",
        required=("ROUTE",),
        prefix=_WP_NAMESPACE,
    )


WORDPRESS_REST_ROUTES = tuple(_wordpress(v) for v in WP_METHODS)
# A ``'methods'`` value that is neither a string, an array nor a ``WP_REST_Server`` constant is not read.
WORDPRESS_REST_ROUTE_DYNAMIC = FrameworkModel(
    model_id="wordpress.rest_route",
    framework=FRAMEWORK,
    languages=LANGUAGES,
    binding=Binding(global_functions=("register_rest_route",)),
    rule=_route_argument(
        {
            "has": {
                "field": "arguments",
                "has": {
                    "kind": "argument",
                    "nthChild": 3,
                    **_methods_entry(
                        {
                            "pattern": "$METHODS",
                            "not": {
                                "any": [
                                    {"kind": "string"},
                                    {"kind": "encapsed_string"},
                                    {"kind": "array_creation_expression"},
                                    {"kind": "class_constant_access_expression", "regex": "^\\\\?WP_REST_Server::"},
                                ]
                            },
                        }
                    ),
                },
            }
        }
    ),
    emit=Emit(kind="endpoint", name="{verb} /wp-json{path}", tokens=(INBOUND_PORT,), path="ROUTE", verb="ANY"),
    derivation=("path_join",),
    doc_key="wordpress.rest_route",
    required=("ROUTE", "METHODS"),
    prefix=_WP_NAMESPACE,
)

_DB_FRAMEWORK = "db_php"
_TABLE_TOKENS = (PERSISTENCE, DOMAIN_ENTITY)


def _eloquent_base(short: str, qualified: str, import_clause: str) -> dict[str, Any]:
    return {
        "has": {
            "kind": "base_clause",
            "has": {
                "any": [
                    {"regex": rf"(?i)^\\?{qualified}$"},
                    {
                        "all": [
                            {"regex": f"(?i)^{short}$"},
                            {
                                "inside": {
                                    "stopBy": "end",
                                    "kind": "program",
                                    "has": {
                                        "stopBy": "end",
                                        "kind": "namespace_use_clause",
                                        "regex": rf"(?i)^\\?{import_clause}$",
                                    },
                                }
                            },
                        ]
                    },
                ]
            },
        }
    }


_ELOQUENT_BASE = {
    "any": [
        _eloquent_base("Model", r"Illuminate\\Database\\Eloquent\\Model", r"Illuminate\\Database\\Eloquent\\Model"),
        _eloquent_base(
            "Authenticatable",
            r"Illuminate\\Foundation\\Auth\\User",
            r"Illuminate\\Foundation\\Auth\\User\s+as\s+Authenticatable",
        ),
    ]
}
_ELOQUENT_OVERRIDE = {
    "has": {
        "kind": "declaration_list",
        "has": {
            "kind": "property_declaration",
            "has": {
                "kind": "property_element",
                "all": [
                    {"has": {"kind": "variable_name", "regex": r"^\$table$"}},
                    {"has": {"nthChild": 2, "pattern": "$TABLE"}},
                ],
            },
        },
    }
}


def _eloquent(model_id: str, emit: Emit, override: bool = False) -> FrameworkModel:
    return FrameworkModel(
        model_id=model_id,
        framework=_DB_FRAMEWORK,
        languages=LANGUAGES,
        binding=Binding(path_globs=("*",)),
        rule={
            "rule": {
                "kind": "class_declaration",
                "all": [
                    {"has": {"field": "name", "pattern": "$NAME"}},
                    _ELOQUENT_BASE,
                    _ELOQUENT_OVERRIDE if override else {"not": _ELOQUENT_OVERRIDE},
                ],
            }
        },
        emit=emit,
        required=("TABLE",) if emit.kind == "table" else (),
        doc_key="laravel.eloquent_table",
    )


_LARAVEL_COLUMN_TYPES = (
    "bigIncrements",
    "bigInteger",
    "binary",
    "boolean",
    "char",
    "date",
    "dateTime",
    "dateTimeTz",
    "decimal",
    "double",
    "enum",
    "float",
    "foreignId",
    "foreignUlid",
    "foreignUuid",
    "geography",
    "geometry",
    "increments",
    "integer",
    "ipAddress",
    "json",
    "jsonb",
    "longText",
    "macAddress",
    "mediumIncrements",
    "mediumInteger",
    "mediumText",
    "set",
    "smallIncrements",
    "smallInteger",
    "string",
    "text",
    "time",
    "timeTz",
    "timestamp",
    "timestampTz",
    "tinyIncrements",
    "tinyInteger",
    "tinyText",
    "ulid",
    "unsignedBigInteger",
    "unsignedInteger",
    "unsignedMediumInteger",
    "unsignedSmallInteger",
    "unsignedTinyInteger",
    "uuid",
    "vector",
    "year",
)
_LARAVEL_MORPHS = (
    "morphs",
    "nullableMorphs",
    "uuidMorphs",
    "nullableUuidMorphs",
    "ulidMorphs",
    "nullableUlidMorphs",
)
_LARAVEL_DEFAULT_COLUMNS = {
    "id": "id",
    "softDeletes": "deleted_at",
    "softDeletesTz": "deleted_at",
    "rememberToken": "remember_token",
}
_LARAVEL_TIMESTAMPS = ("timestamps", "timestampsTz", "nullableTimestamps")
_BLUEPRINT = {"has": {"field": "object", "pattern": "$BLUEPRINT"}}


def _blueprint_method(methods: tuple[str, ...], capture: str = "") -> dict[str, Any]:
    name = {"field": "name", "regex": _words(methods)}
    if capture:
        name["pattern"] = f"${capture}"
    return {"has": name}


def _column_name(capture: str) -> dict[str, Any]:
    return {
        "has": {
            "field": "arguments",
            "has": {
                "kind": "argument",
                "nthChild": 1,
                "has": {
                    "any": [{"kind": "string"}, {"kind": "encapsed_string", "not": {"has": {"kind": "variable_name"}}}],
                    "pattern": f"${capture}",
                },
            },
        }
    }


def _blueprint_closure(rule: dict[str, Any]) -> dict[str, Any]:
    return {
        "has": {
            "field": "arguments",
            "has": {
                "kind": "argument",
                "nthChild": 2,
                "has": {"kind": "anonymous_function", **rule},
            },
        }
    }


def _blueprint_column(position: int) -> dict[str, Any]:
    explicit = (*_LARAVEL_COLUMN_TYPES, *_LARAVEL_DEFAULT_COLUMNS)
    column = {
        "kind": "member_call_expression",
        "all": [
            _BLUEPRINT,
            _blueprint_method((*explicit, *_LARAVEL_TIMESTAMPS, *_LARAVEL_MORPHS)),
        ],
    }
    statement = {"kind": "expression_statement", "has": {"stopBy": "end", **column}}
    capture = {
        "any": [
            {"all": [_blueprint_method(explicit), _column_name(f"C{position}")]},
            {
                "all": [
                    {"not": _argument(1)},
                    {
                        "any": [
                            _blueprint_method((method,), f"HELPER_{method.upper()}{position}")
                            for method in _LARAVEL_DEFAULT_COLUMNS
                        ]
                    },
                ]
            },
            _blueprint_method(_LARAVEL_TIMESTAMPS, f"TS{position}"),
            {"all": [_blueprint_method(_LARAVEL_MORPHS), _column_name(f"MORPH{position}")]},
        ]
    }
    return _blueprint_closure(
        {
            "has": {
                "kind": "compound_statement",
                "has": {
                    "all": [
                        statement,
                        {"nthChild": {"position": position, "ofRule": statement}},
                        {"has": {"stopBy": "end", "all": [column, capture]}},
                    ]
                },
            }
        }
    )


def _blueprint_output(capture: str, replace: str, by: str) -> dict[str, Any]:
    return {"replace": {"source": f"${capture}", "replace": replace, "by": by}}


_BLUEPRINT_SLOTS = range(1, 33)
_MORPH_TEXT = r"^['\"]([^'\"]+)['\"]$"
_BLUEPRINT_MEMBER_TRANSFORMS = {
    output: transform
    for n in _BLUEPRINT_SLOTS
    for output, transform in {
        **{
            f"DEFAULT_{method.upper()}{n}": _blueprint_output(f"HELPER_{method.upper()}{n}", rf"^{method}$", name)
            for method, name in _LARAVEL_DEFAULT_COLUMNS.items()
        },
        f"CREATED{n}": _blueprint_output(f"TS{n}", _words(_LARAVEL_TIMESTAMPS), "created_at"),
        f"UPDATED{n}": _blueprint_output(f"TS{n}", _words(_LARAVEL_TIMESTAMPS), "updated_at"),
        f"MORPH_ID{n}": _blueprint_output(f"MORPH{n}", _MORPH_TEXT, "${1}_id"),
        f"MORPH_TYPE{n}": _blueprint_output(f"MORPH{n}", _MORPH_TEXT, "${1}_type"),
    }.items()
}


LARAVEL_MIGRATION = FrameworkModel(
    model_id="laravel.migration",
    framework=_DB_FRAMEWORK,
    languages=LANGUAGES,
    binding=Binding(
        imports=("Illuminate\\Support\\Facades\\Schema",),
        path_globs=("database/migrations/*.php", "*/database/migrations/*.php"),
    ),
    rule={
        "rule": {
            "kind": "scoped_call_expression",
            "all": [
                {"has": {"field": "scope", "regex": r"(?i)^(?:\\?Illuminate\\Support\\Facades\\)?Schema$"}},
                {"has": {"field": "name", "regex": r"(?i)^(?:create|table)$"}},
                _argument(1, "TABLE"),
                _optional(
                    {
                        "all": [
                            _blueprint_closure(
                                {
                                    "has": {
                                        "kind": "formal_parameters",
                                        "has": {
                                            "kind": "simple_parameter",
                                            "nthChild": 1,
                                            "has": {"kind": "variable_name", "pattern": "$BLUEPRINT"},
                                        },
                                    }
                                }
                            ),
                            *(_optional(_blueprint_column(n), "scoped_call_expression") for n in _BLUEPRINT_SLOTS),
                        ]
                    },
                    "scoped_call_expression",
                ),
            ],
        },
        "transform": _BLUEPRINT_MEMBER_TRANSFORMS,
    },
    emit=Emit(
        kind="table",
        name="{TABLE}",
        tokens=(*_TABLE_TOKENS, "schema_migration"),
        members=tuple(
            f"{part}{n}"
            for n in _BLUEPRINT_SLOTS
            for part in (
                "C",
                *(f"DEFAULT_{method.upper()}" for method in _LARAVEL_DEFAULT_COLUMNS),
                "CREATED",
                "UPDATED",
                "MORPH_ID",
                "MORPH_TYPE",
            )
        ),
    ),
    required=("TABLE",),
    doc_key="laravel.migration_columns",
)


_PHP_HTTP_VERBS = {verb: verb.upper() for verb in ("get", "head", "post", "put", "patch", "delete", "options")}
_PHP_HTTP_VERBS.update((verb, verb) for verb in tuple(_PHP_HTTP_VERBS.values()))
_HTTP_FACADE = r"^(?:\\?Illuminate\\Support\\Facades\\)?Http$"
_HTTP_IMPORT = {
    "inside": {
        "stopBy": "end",
        "kind": "program",
        "has": {
            "stopBy": "end",
            "kind": "namespace_use_clause",
            "regex": r"^\\?Illuminate\\Support\\Facades\\Http$",
        },
    }
}


def _http_facade(method: dict[str, Any], *rules: dict[str, Any]) -> dict[str, Any]:
    return {
        "kind": "scoped_call_expression",
        "all": [
            {"has": {"field": "scope", "regex": _HTTP_FACADE}},
            {"any": [_HTTP_IMPORT, {"has": {"field": "scope", "regex": r"^\\?Illuminate\\Support\\Facades\\Http$"}}]},
            {"has": {"field": "name", **method}},
            *rules,
        ],
    }


_HTTP_BASE = _http_facade({"regex": "^baseUrl$"}, _argument(1, "PREFIX"))
_HTTP_PENDING = {"any": [_HTTP_BASE, {"has": {"stopBy": "end", **_HTTP_BASE}}]}
_HTTP_BASE_PREFIX = Prefix(
    rules=(
        {"rule": {"all": [_HTTP_PENDING, {"kind": "scoped_call_expression", "pattern": "$R"}]}},
        {"rule": {"all": [_HTTP_PENDING, {"kind": "member_call_expression", "pattern": "$R"}]}},
        {
            "rule": {
                "kind": "assignment_expression",
                "all": [
                    {"has": {"field": "left", "pattern": "$R"}},
                    {"has": {"field": "right", **_HTTP_PENDING}},
                ],
            }
        },
    ),
    receiver="R",
)


def _laravel_http_call(method: dict[str, Any], *args: dict[str, Any]) -> dict[str, Any]:
    return {
        "any": [
            _http_facade(method, *args),
            {
                "kind": "member_call_expression",
                "all": [
                    {"has": {"field": "name", **method}},
                    {"has": {"field": "object", "pattern": "$R"}},
                    {
                        "any": [
                            {
                                "has": {
                                    "field": "object",
                                    "any": [
                                        _http_facade({"regex": "."}),
                                        {"has": {"stopBy": "end", **_http_facade({"regex": "."})}},
                                    ],
                                }
                            },
                            {
                                "inside": {
                                    "stopBy": "end",
                                    "kind": "program",
                                    "has": {
                                        "stopBy": "end",
                                        "kind": "assignment_expression",
                                        "all": [
                                            {"has": {"field": "left", "pattern": "$R"}},
                                            {
                                                "has": {
                                                    "field": "right",
                                                    "any": [
                                                        _http_facade({"regex": "."}),
                                                        {"has": {"stopBy": "end", **_http_facade({"regex": "."})}},
                                                    ],
                                                }
                                            },
                                        ],
                                    },
                                }
                            },
                        ]
                    },
                    *args,
                ],
            },
        ]
    }


def _php_client(
    model_id: str, rule: dict[str, Any], verbs: dict[str, str], prefix: Prefix | None = None
) -> FrameworkModel:
    return FrameworkModel(
        model_id=model_id,
        framework="client",
        languages=LANGUAGES,
        binding=Binding(path_globs=("*.php",)),
        rule={"rule": rule},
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
        derivation=("template_path", "verb_table") + (("path_join",) if prefix else ()),
        verb_table=verbs,
        prefix=prefix,
        receiver="R" if prefix else "",
        doc_key=model_id,
    )


LARAVEL_HTTP_CLIENT = _php_client(
    "laravel.http",
    {
        "any": [
            _laravel_http_call(
                {"regex": _words(verb for verb in _PHP_HTTP_VERBS if verb.islower()), "pattern": "$METHOD"},
                _argument(1, "URL"),
            ),
            _laravel_http_call({"regex": "^send$"}, _argument(1, "METHOD"), _argument(2, "URL")),
        ]
    },
    _PHP_HTTP_VERBS,
    _HTTP_BASE_PREFIX,
)


def _php_function(name: str, *args: dict[str, Any], captured: str = "") -> dict[str, Any]:
    function = {"field": "function", "regex": name}
    if captured:
        function["pattern"] = f"${captured}"
    return {"kind": "function_call_expression", "all": [{"has": function}, *args]}


_WP_REMOTE_FUNCTIONS = {
    f"{prefix}_{verb}": verb.upper() for prefix in ("wp_remote", "wp_safe_remote") for verb in ("get", "post", "head")
}
_WP_REMOTE_DEFAULTS = {"wp_remote_request": "GET", "wp_safe_remote_request": "GET"}
_WP_REMOTE_METHOD = {
    "has": {
        "field": "arguments",
        "has": {
            "nthChild": 2,
            "kind": "argument",
            "has": {
                "kind": "array_creation_expression",
                "has": {
                    "kind": "array_element_initializer",
                    "all": [
                        {"has": {"nthChild": 1, "kind": "string", "regex": r"""^['"]method['"]$"""}},
                        {"has": {"nthChild": 2, "pattern": "$METHOD"}},
                    ],
                },
            },
        },
    }
}
WORDPRESS_HTTP_CLIENT = _php_client(
    "wordpress.remote",
    {
        "any": [
            _php_function(_words(_WP_REMOTE_FUNCTIONS), _argument(1, "URL"), captured="METHOD"),
            _php_function(_words(_WP_REMOTE_DEFAULTS), _argument(1, "URL"), _WP_REMOTE_METHOD),
            _php_function(
                _words(_WP_REMOTE_DEFAULTS),
                _argument(1, "URL"),
                {"not": _WP_REMOTE_METHOD},
                captured="METHOD",
            ),
        ]
    },
    {**_PHP_HTTP_VERBS, **_WP_REMOTE_FUNCTIONS, **_WP_REMOTE_DEFAULTS},
)

PHP_STREAM_CLIENT = _php_client(
    "php.stream",
    {
        "any": [
            _php_function(
                "^file_get_contents$",
                {
                    "has": {
                        "field": "arguments",
                        "has": {
                            "nthChild": 1,
                            "kind": "argument",
                            "has": {
                                "pattern": "$URL",
                                "regex": r"""^['"]https?://""",
                            },
                        },
                    }
                },
                captured="METHOD",
            ),
            _php_function("^curl_init$", _argument(1, "URL"), captured="METHOD"),
        ]
    },
    {"file_get_contents": "GET", "curl_init": "ANY"},
)


AUTH_FRAMEWORK = "auth"
ACCESS_CONTROL = "access_control"
_AUTH_TOKENS = (AUTHORIZATION, ACCESS_CONTROL)

_LARAVEL_AUTH_STRING: dict[str, Any] = {
    "any": [{"kind": "string"}, {"kind": "encapsed_string"}],
    "regex": r"""^['"](?:auth(?::[^'"]+|\.basic)?|can:[^'"]+)['"]$""",
}
_LARAVEL_AUTH_ARGS: dict[str, Any] = {
    "has": {"field": "arguments", "has": {"stopBy": "end", **_LARAVEL_AUTH_STRING}}
}
_LARAVEL_AUTH_CALL: dict[str, Any] = {
    "any": [
        _facade("^middleware$", _LARAVEL_AUTH_ARGS),
        {
            "kind": "member_call_expression",
            "all": [{"has": {"field": "name", "regex": "^middleware$"}}, _LARAVEL_AUTH_ARGS],
        },
    ]
}

LARAVEL_AUTH_MIDDLEWARE = FrameworkModel(
    model_id="laravel.auth_middleware",
    framework=AUTH_FRAMEWORK,
    languages=LANGUAGES,
    binding=Binding(path_globs=(*_WEB_GLOBS, *_API_GLOBS)),
    rule={
        "rule": {
            "kind": "member_call_expression",
            "all": [
                {"has": {"field": "object", "regex": r"^\\?Route::"}},
                {
                    "any": [
                        {"all": [{"has": {"field": "name", "regex": "^middleware$"}}, _LARAVEL_AUTH_ARGS]},
                        _in_chain(_LARAVEL_AUTH_CALL),
                    ]
                },
            ],
        }
    },
    emit=Emit(kind="augment", augment=_AUTH_TOKENS),
    doc_key="laravel.auth_middleware",
)


MODELS: tuple[FrameworkModel, ...] = (
    LARAVEL_ROUTE,
    LARAVEL_API_ROUTE,
    LARAVEL_RESOURCE,
    LARAVEL_API_RESOURCE,
    LARAVEL_RESOURCE_ONLY,
    LARAVEL_API_FILE_RESOURCE,
    LARAVEL_API_FILE_API_RESOURCE,
    LARAVEL_API_FILE_RESOURCE_ONLY,
    *WORDPRESS_REST_ROUTES,
    WORDPRESS_REST_ROUTE_DYNAMIC,
    _eloquent("eloquent.model", Emit(kind="table", name="{TABLE}", tokens=_TABLE_TOKENS, declaration="NAME"), True),
    _eloquent("eloquent.entity", Emit(kind="entity", name="{NAME}", tokens=(DOMAIN_ENTITY,), declaration="NAME")),
    _eloquent(
        "eloquent.snake_case_table", Emit(kind="table", name="{NAME}", tokens=(PERSISTENCE,), declaration="NAME")
    ),
    LARAVEL_MIGRATION,
    LARAVEL_HTTP_CLIENT,
    WORDPRESS_HTTP_CLIENT,
    PHP_STREAM_CLIENT,
    LARAVEL_AUTH_MIDDLEWARE,
)

__all__ = ["FRAMEWORK", "LANGUAGES", "MODELS"]
