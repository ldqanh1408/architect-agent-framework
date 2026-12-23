"""Python endpoint models (P06-68, SPEC_25 S25.64): FastAPI, Flask, Django URLconf.

Each model is data for the engine in ``stage1_bindings``. A file is bound by the framework import the code index read
(``fastapi``, ``flask``, ``django.urls``); a decorator such as ``@router.post("/x")`` in a file that imports none of
them yields nothing (the unbound decorator rule of the Python parser is gone).

Prefixes join within one file only, in the order the documentation gives:

- FastAPI: ``app.include_router(router, prefix=P)`` puts ``P`` before the ``APIRouter(prefix=...)`` of ``router``;
- Flask: ``app.register_blueprint(bp, url_prefix=P)`` replaces the ``Blueprint(..., url_prefix=...)`` of ``bp``;
- Django: an inline ``path(P, include([...]))`` puts ``P`` before the routes of its list. ``include("x.urls")`` names
  another file and is not followed.

Not modelled: FastAPI ``@app.websocket``, a router included into another router, nested blueprints, Flask
``MethodView`` classes (an ``add_url_rule`` of ``X.as_view(...)`` without ``methods`` is undecided), Django REST
Framework routers and viewsets.

Persistence models (P06-70, SPEC_25 S25.66, family ``db_python``) follow table-name rule T:

- T.1, a literal table name, is a decided ``table``: SQLAlchemy ``Table("x", ...)`` and ``__tablename__ = "x"``,
  SQLModel and Flask-SQLAlchemy ``__tablename__``, Django ``Meta.db_table``;
- T.2, a documented verbatim identifier: a SQLModel ``table=True`` class without ``__tablename__`` is the table of
  its class name (SQLModel lowercases it; the ledger lowercases every table name);
- T.3, a default that needs snake_case or an app label: a Flask-SQLAlchemy ``db.Model`` without ``__tablename__``
  and a Django model without ``db_table`` are a decided ``entity`` and an undecided ``table`` whose model id names
  the convention. No name is derived.

Columns are the mapped attributes in source order, a literal column name in place of the attribute name
(``Column("c")``, ``mapped_column("c")``, ``sa_column=Column("c")``, ``db_column="c"``); at most ``MAX_COLUMNS`` of
them are read. Not read: relationships, Alembic and Django migrations, ``apps.py``, an inherited ``__tablename__``.
"""

from __future__ import annotations

from typing import Any

from .stage1_models import Binding, Emit, FrameworkModel, Prefix
from .stage1_parsers_base import AUTHORIZATION, DOMAIN_ENTITY, INBOUND_PORT, OUTBOUND_CALL, PERSISTENCE

FRAMEWORK = "web_python"
DB_FRAMEWORK = "db_python"
LANGUAGES = frozenset({"python"})
# The columns a persistence model reads, as captures ``C1`` .. ``C<MAX_COLUMNS>`` (the n-th column of the class).
MAX_COLUMNS = 32
COLUMNS = tuple(f"C{n}" for n in range(1, MAX_COLUMNS + 1))

FASTAPI_VERBS = {
    "get": "GET",
    "put": "PUT",
    "post": "POST",
    "delete": "DELETE",
    "options": "OPTIONS",
    "head": "HEAD",
    "patch": "PATCH",
    "trace": "TRACE",
}
FLASK_VERBS = {"get": "GET", "post": "POST", "put": "PUT", "delete": "DELETE", "patch": "PATCH"}


def _words(words: Any) -> str:
    return "^(" + "|".join(sorted(words)) + ")$"


def _kwarg(name: str, capture: str) -> dict[str, Any]:
    """A keyword argument ``name=<value>`` whose value is captured as ``$capture``."""
    return {
        "kind": "keyword_argument",
        "all": [
            {"has": {"field": "name", "regex": f"^{name}$"}},
            {"has": {"field": "value", "pattern": f"${capture}"}},
        ],
    }


def _first_positional(capture: str) -> dict[str, Any]:
    """The call's first argument, when it is positional, captured as ``$capture``."""
    return {
        "has": {
            "field": "arguments",
            "has": {"nthChild": 1, "not": {"kind": "keyword_argument"}, "pattern": f"${capture}"},
        }
    }


def _method_call(attribute: str) -> dict[str, Any]:
    """A call ``$R.<attribute>(...)``; ``attribute`` is a regex over the called attribute (captured as ``$VERB``)."""
    return {
        "has": {
            "field": "function",
            "kind": "attribute",
            "all": [
                {"has": {"field": "object", "pattern": "$R"}},
                {"has": {"field": "attribute", "regex": attribute, "pattern": "$VERB"}},
            ],
        }
    }


def _decorated(call: dict[str, Any]) -> dict[str, Any]:
    """A decorated function one of whose decorators is ``call``; the function name is captured as ``$FN``."""
    return {
        "rule": {
            "kind": "decorated_definition",
            "all": [
                {"has": {"kind": "decorator", "has": {"kind": "call", **call}}},
                {"has": {"field": "definition", "has": {"field": "name", "pattern": "$FN"}}},
            ],
        }
    }


def _optional(rule: dict[str, Any], kind: str) -> dict[str, Any]:
    """``rule`` when it holds (its captures are taken), otherwise any node of ``kind``."""
    return {"any": [rule, {"kind": kind}]}


def _call_to(function: str) -> dict[str, Any]:
    return {"kind": "call", "has": {"field": "function", "regex": function}}


# --- FastAPI -------------------------------------------------------------------------------------------------------
_FASTAPI_ROUTER = "^(fastapi\\.)?APIRouter$"
_FASTAPI_BINDING = Binding(
    imports=("fastapi",),
    factories=("FastAPI", "APIRouter", "fastapi.FastAPI", "fastapi.APIRouter"),
    types=("FastAPI", "APIRouter", "fastapi.FastAPI", "fastapi.APIRouter"),
)
# The prefixes of a router's routes, outermost first: ``include_router(router, prefix=P)`` is matched on the
# assignment of ``router`` (it starts before the ``APIRouter(...)`` call, so it is joined first), the router's own
# ``prefix=`` on the call.
_FASTAPI_PREFIX = Prefix(
    rules=(
        {
            "rule": {
                "kind": "assignment",
                "all": [
                    {"has": {"field": "left", "pattern": "$R"}},
                    {"has": {"field": "right", **_call_to(_FASTAPI_ROUTER)}},
                    {
                        "inside": {
                            "stopBy": "end",
                            "kind": "module",
                            "has": {
                                "stopBy": "end",
                                "kind": "call",
                                "all": [
                                    {
                                        "has": {
                                            "field": "function",
                                            "kind": "attribute",
                                            "has": {"field": "attribute", "regex": "^include_router$"},
                                        }
                                    },
                                    {"has": {"field": "arguments", "has": {"nthChild": 1, "pattern": "$R"}}},
                                    {"has": {"field": "arguments", "has": _kwarg("prefix", "PREFIX")}},
                                ],
                            },
                        }
                    },
                ],
            }
        },
        {
            "rule": {
                **_call_to(_FASTAPI_ROUTER),
                "all": [
                    {"has": {"field": "arguments", "has": _kwarg("prefix", "PREFIX")}},
                    {"inside": {"kind": "assignment", "has": {"field": "left", "pattern": "$R"}}},
                ],
            }
        },
    ),
    receiver="R",
)

FASTAPI_ROUTE = FrameworkModel(
    model_id="fastapi.route",
    framework=FRAMEWORK,
    languages=LANGUAGES,
    binding=_FASTAPI_BINDING,
    rule=_decorated({"all": [_method_call(_words(FASTAPI_VERBS)), _first_positional("PATH")]}),
    emit=Emit(
        kind="endpoint",
        name="{verb} {path}",
        tokens=(INBOUND_PORT,),
        path="PATH",
        verb_capture="VERB",
        declaration="FN",
    ),
    derivation=("verb_table", "path_join"),
    doc_key="fastapi.route",
    required=("PATH",),
    receiver="R",
    prefix=_FASTAPI_PREFIX,
    verb_table=FASTAPI_VERBS,
)

FASTAPI_API_ROUTE = FrameworkModel(
    model_id="fastapi.api_route",
    framework=FRAMEWORK,
    languages=LANGUAGES,
    binding=_FASTAPI_BINDING,
    # ``methods=[...]`` as written; without it the route answers GET.
    rule=_decorated(
        {
            "all": [
                _method_call("^api_route$"),
                _first_positional("PATH"),
                _optional({"has": {"field": "arguments", "has": _kwarg("methods", "M")}}, "call"),
            ]
        }
    ),
    emit=Emit(
        kind="endpoint", name="{verb} {path}", tokens=(INBOUND_PORT,), path="PATH", verb_capture="M", declaration="FN"
    ),
    derivation=("verbatim", "path_join", "documented_default"),
    doc_key="fastapi.api_route",
    required=("PATH", "M"),
    receiver="R",
    prefix=_FASTAPI_PREFIX,
    defaults={"M": "GET"},
)

# --- Flask ---------------------------------------------------------------------------------------------------------
_FLASK_BLUEPRINT = "^(flask\\.)?Blueprint$"
_FLASK_BINDING = Binding(
    imports=("flask",),
    factories=("Flask", "Blueprint", "flask.Flask", "flask.Blueprint"),
    types=("Flask", "Blueprint", "flask.Flask", "flask.Blueprint"),
)


def _registers(receiver: str, prefix: dict[str, Any] | None) -> dict[str, Any]:
    """A call ``$APP.register_blueprint($<receiver>, ...)``, with ``prefix`` among its arguments when given."""
    rules: list[dict[str, Any]] = [
        {
            "has": {
                "field": "function",
                "kind": "attribute",
                "has": {"field": "attribute", "regex": "^register_blueprint$"},
            }
        },
        {"has": {"field": "arguments", "has": {"nthChild": 1, "pattern": f"${receiver}"}}},
    ]
    if prefix is not None:
        rules.append({"has": {"field": "arguments", "has": prefix}})
    return {"kind": "call", "all": rules}


# ``register_blueprint(bp, url_prefix=P)`` replaces the blueprint's own ``url_prefix``: the own one is read only when
# the same file registers ``bp`` without one.
_FLASK_PREFIX = Prefix(
    rules=(
        {
            "rule": {
                **_call_to(_FLASK_BLUEPRINT),
                "all": [
                    {"has": {"field": "arguments", "has": _kwarg("url_prefix", "PREFIX")}},
                    {"inside": {"kind": "assignment", "has": {"field": "left", "pattern": "$R"}}},
                    {
                        "not": {
                            "inside": {
                                "stopBy": "end",
                                "kind": "module",
                                "has": {
                                    "stopBy": "end",
                                    **_registers(
                                        "R",
                                        {"kind": "keyword_argument", "has": {"field": "name", "regex": "^url_prefix$"}},
                                    ),
                                },
                            }
                        }
                    },
                ],
            }
        },
        {"rule": _registers("R", _kwarg("url_prefix", "PREFIX"))},
    ),
    receiver="R",
)

FLASK_ROUTE = FrameworkModel(
    model_id="flask.route",
    framework=FRAMEWORK,
    languages=LANGUAGES,
    binding=_FLASK_BINDING,
    # ``methods=[...]`` as written; without it the rule answers GET.
    rule=_decorated(
        {
            "all": [
                _method_call("^route$"),
                _first_positional("PATH"),
                _optional({"has": {"field": "arguments", "has": _kwarg("methods", "M")}}, "call"),
            ]
        }
    ),
    emit=Emit(
        kind="endpoint", name="{verb} {path}", tokens=(INBOUND_PORT,), path="PATH", verb_capture="M", declaration="FN"
    ),
    derivation=("verbatim", "path_join", "documented_default"),
    doc_key="flask.route",
    required=("PATH", "M"),
    receiver="R",
    prefix=_FLASK_PREFIX,
    defaults={"M": "GET"},
)

FLASK_METHOD_ROUTE = FrameworkModel(
    model_id="flask.method_route",
    framework=FRAMEWORK,
    languages=LANGUAGES,
    binding=_FLASK_BINDING,
    rule=_decorated({"all": [_method_call(_words(FLASK_VERBS)), _first_positional("PATH")]}),
    emit=Emit(
        kind="endpoint",
        name="{verb} {path}",
        tokens=(INBOUND_PORT,),
        path="PATH",
        verb_capture="VERB",
        declaration="FN",
    ),
    derivation=("verb_table", "path_join"),
    doc_key="flask.method_route",
    required=("PATH",),
    receiver="R",
    prefix=_FLASK_PREFIX,
    verb_table=FLASK_VERBS,
)

FLASK_ADD_URL_RULE = FrameworkModel(
    model_id="flask.add_url_rule",
    framework=FRAMEWORK,
    languages=LANGUAGES,
    binding=_FLASK_BINDING,
    # ``methods=[...]`` as written; a ``view_func=X.as_view(...)`` without it takes the methods of the view class,
    # which are not read (the view is captured as the verb: not a literal, so the item is undecided); otherwise GET.
    rule={
        "rule": {
            "kind": "call",
            "all": [
                _method_call("^add_url_rule$"),
                _first_positional("PATH"),
                {
                    "any": [
                        {"has": {"field": "arguments", "has": _kwarg("methods", "M")}},
                        {
                            "has": {
                                "field": "arguments",
                                "has": {
                                    "kind": "keyword_argument",
                                    "all": [
                                        {"has": {"field": "name", "regex": "^view_func$"}},
                                        {
                                            "has": {
                                                "field": "value",
                                                "pattern": "$M",
                                                "kind": "call",
                                                "has": {
                                                    "field": "function",
                                                    "kind": "attribute",
                                                    "has": {"field": "attribute", "regex": "^as_view$"},
                                                },
                                            }
                                        },
                                    ],
                                },
                            }
                        },
                        {"kind": "call"},
                    ]
                },
            ],
        }
    },
    emit=Emit(kind="endpoint", name="{verb} {path}", tokens=(INBOUND_PORT,), path="PATH", verb_capture="M"),
    derivation=("verbatim", "path_join", "documented_default"),
    doc_key="flask.add_url_rule",
    required=("PATH", "M"),
    receiver="R",
    prefix=_FLASK_PREFIX,
    defaults={"M": "GET"},
)

# --- Django --------------------------------------------------------------------------------------------------------
_DJANGO_PATH = "^(django\\.urls\\.)?(path|re_path)$"
_INCLUDE = {"kind": "call", "has": {"field": "function", "regex": "^(django\\.urls\\.)?include$"}}

DJANGO_URLCONF = FrameworkModel(
    model_id="django.urlconf",
    framework=FRAMEWORK,
    languages=LANGUAGES,
    binding=Binding(imports=("django.urls",)),
    # An element ``path(route, view)`` / ``re_path(regex, view)`` of ``urlpatterns``; a ``path(P, include(...))`` is a
    # prefix, not a route. The view decides the methods: ANY.
    rule={
        "rule": {
            **_call_to(_DJANGO_PATH),
            "all": [
                {"has": {"field": "arguments", "has": {"nthChild": 1, "pattern": "$PATH"}}},
                {"not": {"has": {"field": "arguments", "has": _INCLUDE}}},
                {
                    "inside": {
                        "stopBy": "end",
                        "kind": "expression_statement",
                        "has": {
                            "any": [{"kind": "assignment"}, {"kind": "augmented_assignment"}],
                            "has": {"field": "left", "regex": "^urlpatterns$"},
                        },
                    }
                },
            ],
        }
    },
    emit=Emit(kind="endpoint", name="{verb} {path}", tokens=(INBOUND_PORT,), path="PATH", verb="ANY"),
    derivation=("token_replacement", "path_join"),
    doc_key="django.urlconf",
    required=("PATH",),
    prefix=Prefix(
        rules=(
            {
                "rule": {
                    **_call_to(_DJANGO_PATH),
                    "all": [
                        {"has": {"field": "arguments", "has": {"nthChild": 1, "pattern": "$PREFIX"}}},
                        {
                            "has": {
                                "field": "arguments",
                                "has": {**_INCLUDE, "has": {"field": "arguments", "has": {"kind": "list"}}},
                            }
                        },
                    ],
                }
            },
        ),
    ),
    # A ``re_path`` regex is anchored: ``^`` and ``$`` are not part of the path.
    replacements=((r"^\^", ""), (r"\$$", "")),
)

# --- Persistence (db_python) ---------------------------------------------------------------------------------------
_NAME = {"has": {"field": "name", "pattern": "$NAME"}}
_SA_COLUMN_CALL = "^(\\w+\\.)*(Column|mapped_column)$"


def _calls(function: str, *rules: dict[str, Any]) -> dict[str, Any]:
    """A call of ``function`` (a regex over the called name) that meets ``rules``."""
    return {"kind": "call", "all": [{"has": {"field": "function", "regex": function}}, *rules]}


def _first_string(capture: str) -> dict[str, Any]:
    """The call's first argument, a string, captured as ``$capture``."""
    return {"has": {"field": "arguments", "has": {"nthChild": 1, "kind": "string", "pattern": f"${capture}"}}}


def _keyword(name: str, value: dict[str, Any]) -> dict[str, Any]:
    return {
        "has": {
            "field": "arguments",
            "has": {
                "kind": "keyword_argument",
                "all": [{"has": {"field": "name", "regex": f"^{name}$"}}, {"has": {"field": "value", **value}}],
            },
        }
    }


def _statement(*rules: dict[str, Any]) -> dict[str, Any]:
    """A statement ``left[: type] = right`` of a class body whose assignment meets ``rules``."""
    return {"kind": "expression_statement", "has": {"kind": "assignment", "all": list(rules)}}


def _assigns(name: str, value: dict[str, Any]) -> dict[str, Any]:
    """The class body assigns ``name`` (a regex) a value that meets ``value``."""
    return {
        "has": {
            "field": "body",
            "has": _statement({"has": {"field": "left", "regex": name}}, {"has": {"field": "right", **value}}),
        }
    }


def _columns(container: str, column: dict[str, Any], name: Any, fallback: str) -> list[dict[str, Any]]:
    """Per capture ``C<n>``: the name (``name(capture)``) of the n-th child of the ``container`` field that meets
    ``column``, or nothing when there is none (``fallback`` is the kind of the node the rule matches)."""
    return [
        {
            "any": [
                {
                    "has": {
                        "field": container,
                        "has": {"all": [column, {"nthChild": {"position": n, "ofRule": column}}, name(capture)]},
                    }
                },
                {"kind": fallback},
            ]
        }
        for n, capture in enumerate(COLUMNS, 1)
    ]


def _attribute_or(capture: str, override: dict[str, Any]) -> dict[str, Any]:
    """The literal column name ``override`` captures, else the attribute name."""
    return {"has": {"kind": "assignment", "any": [override, {"has": {"field": "left", "pattern": f"${capture}"}}]}}


# ``x = Column(...)``, ``x = mapped_column(...)``, ``x: Mapped[T] = mapped_column(...)`` or ``x: Mapped[T]``; a
# ``relationship()`` is not a column.
_SA_COLUMN = _statement(
    {"has": {"field": "left", "kind": "identifier"}},
    {
        "any": [
            {"has": {"field": "right", **_calls(_SA_COLUMN_CALL)}},
            {
                "all": [
                    {"has": {"field": "type", "regex": "^(\\w+\\.)*Mapped\\["}},
                    {"not": {"has": {"field": "right", "regex": "."}}},
                ]
            },
        ]
    },
)


def _sa_column_name(capture: str) -> dict[str, Any]:
    return _attribute_or(capture, {"has": {"field": "right", **_calls(_SA_COLUMN_CALL, _first_string(capture))}})


_SA_COLUMNS = _columns("body", _SA_COLUMN, _sa_column_name, "class_definition")
_TABLE_TRUE = {
    "has": {
        "field": "superclasses",
        "has": {
            "kind": "keyword_argument",
            "all": [{"has": {"field": "name", "regex": "^table$"}}, {"has": {"field": "value", "regex": "^True$"}}],
        },
    }
}
_TABLENAME = _assigns("^__tablename__$", {"pattern": "$TABLE"})
_HAS_TABLENAME = _assigns("^__tablename__$", {"regex": "."})


def _class(*rules: dict[str, Any]) -> dict[str, Any]:
    return {"rule": {"kind": "class_definition", "all": [_NAME, *rules]}}


# What a persistence model emits, by rule T: (kind, name, tokens, required captures).
# - ``table``: T.1, the literal ``$TABLE`` (a dynamic one is undecided);
# - ``class_table``: T.2, the class name as written;
# - ``entity``: the entity of a T.3 class;
# - ``default_table``: the table of a T.3 class. Its rule never captures ``$TABLE``, so the table is undecided
#   ("TABLE is absent") with ``persistence_requirement`` as a candidate token, and the model id names the convention.
_DB_EMITS: dict[str, tuple[str, str, tuple[str, ...], tuple[str, ...]]] = {
    "table": ("table", "{TABLE}", (PERSISTENCE, DOMAIN_ENTITY), ("TABLE",)),
    "class_table": ("table", "{NAME}", (PERSISTENCE, DOMAIN_ENTITY), ()),
    "entity": ("entity", "{NAME}", (DOMAIN_ENTITY,), ()),
    "default_table": ("table", "{NAME}", (PERSISTENCE,), ("TABLE",)),
}


def _db_model(
    model_id: str, binding: Binding, rule: dict[str, Any], emits: str, doc_key: str, receiver: str = ""
) -> FrameworkModel:
    """A persistence model of a class (``$NAME``) with its columns; ``emits`` is a ``_DB_EMITS`` key."""
    kind, name, tokens, required = _DB_EMITS[emits]
    return FrameworkModel(
        model_id=model_id,
        framework=DB_FRAMEWORK,
        languages=LANGUAGES,
        binding=binding,
        rule=rule,
        emit=Emit(kind=kind, name=name, tokens=tokens, members=COLUMNS, declaration="NAME"),
        doc_key=doc_key,
        required=required,
        receiver=receiver,
    )


_SA_BINDING = Binding(imports=("sqlalchemy",))

SQLALCHEMY_TABLE = FrameworkModel(
    model_id="sqlalchemy.table",
    framework=DB_FRAMEWORK,
    languages=LANGUAGES,
    binding=_SA_BINDING,
    # ``Table("x", metadata, Column("a", ...), ...)``, at module level or as a class's ``__table__``.
    rule={
        "rule": _calls(
            "^(\\w+\\.)*Table$",
            {
                "has": {
                    "field": "arguments",
                    "has": {"nthChild": 1, "not": {"kind": "keyword_argument"}, "pattern": "$TABLE"},
                }
            },
            *_columns(
                "arguments",
                _calls("^(\\w+\\.)*Column$"),
                _first_string,
                "call",
            ),
        )
    },
    emit=Emit(kind="table", name="{TABLE}", tokens=(PERSISTENCE, DOMAIN_ENTITY), members=COLUMNS),
    doc_key="sqlalchemy.table",
    required=("TABLE",),
)

# A declarative class (it has a base) with ``__tablename__``; a SQLModel ``table=True`` class is SQLModel's.
SQLALCHEMY_DECLARATIVE = _db_model(
    "sqlalchemy.declarative",
    _SA_BINDING,
    _class(
        {"has": {"field": "superclasses", "regex": "."}},
        {"not": _TABLE_TRUE},
        _TABLENAME,
        *_SA_COLUMNS,
    ),
    "table",
    "sqlalchemy.declarative",
)

# --- SQLModel: ``class X(SQLModel, table=True)``; the columns are the annotated fields --------------------------------
_SQLMODEL_BINDING = Binding(imports=("sqlmodel",))
_SQLMODEL_CLASS = [
    {"has": {"field": "superclasses", "has": {"regex": "^(sqlmodel\\.)?SQLModel$"}}},
    _TABLE_TRUE,
]
_SQLMODEL_COLUMN = _statement(
    {"has": {"field": "left", "kind": "identifier", "not": {"regex": "^__"}}},
    {"has": {"field": "type", "not": {"regex": "^(\\w+\\.)*ClassVar\\b"}}},
    {"not": {"has": {"field": "right", **_calls("^(\\w+\\.)*Relationship$")}}},
)


def _sqlmodel_column_name(capture: str) -> dict[str, Any]:
    sa_column = _keyword("sa_column", _calls("^(\\w+\\.)*Column$", _first_string(capture)))
    return _attribute_or(capture, {"has": {"field": "right", **_calls("^(\\w+\\.)*Field$", sa_column)}})


_SQLMODEL_COLUMNS = _columns("body", _SQLMODEL_COLUMN, _sqlmodel_column_name, "class_definition")

SQLMODEL_TABLE = _db_model(
    "sqlmodel.table",
    _SQLMODEL_BINDING,
    _class(*_SQLMODEL_CLASS, _TABLENAME, *_SQLMODEL_COLUMNS),
    "table",
    "sqlmodel.table",
)
SQLMODEL_DEFAULT_TABLE = _db_model(
    "sqlmodel.default_table",
    _SQLMODEL_BINDING,
    _class(*_SQLMODEL_CLASS, {"not": _HAS_TABLENAME}, *_SQLMODEL_COLUMNS),
    "class_table",
    "sqlmodel.table",
)

# --- Flask-SQLAlchemy: ``class X(db.Model)`` with ``db = SQLAlchemy(...)`` in the same file -------------------------
_FLASK_SA_BINDING = Binding(
    imports=("flask_sqlalchemy",),
    factories=("SQLAlchemy", "flask_sqlalchemy.SQLAlchemy"),
    types=("SQLAlchemy", "flask_sqlalchemy.SQLAlchemy"),
)
_DB_MODEL = {
    "has": {
        "field": "superclasses",
        "has": {
            "kind": "attribute",
            "all": [{"has": {"field": "object", "pattern": "$R"}}, {"has": {"field": "attribute", "regex": "^Model$"}}],
        },
    }
}

FLASK_SQLALCHEMY_TABLE = _db_model(
    "flask_sqlalchemy.table",
    _FLASK_SA_BINDING,
    _class(_DB_MODEL, _TABLENAME, *_SA_COLUMNS),
    "table",
    "flask_sqlalchemy.model",
    receiver="R",
)
# Without ``__tablename__`` the table is the class name in snake_case: an entity, and a table that is not decided.
FLASK_SQLALCHEMY_ENTITY = _db_model(
    "flask_sqlalchemy.entity",
    _FLASK_SA_BINDING,
    _class(_DB_MODEL, {"not": _HAS_TABLENAME}, *_SA_COLUMNS),
    "entity",
    "flask_sqlalchemy.model",
    receiver="R",
)
FLASK_SQLALCHEMY_SNAKE_CASE_TABLE = _db_model(
    "flask_sqlalchemy.snake_case_table",
    _FLASK_SA_BINDING,
    _class(_DB_MODEL, {"not": _HAS_TABLENAME}, *_SA_COLUMNS),
    "default_table",
    "flask_sqlalchemy.model",
    receiver="R",
)

# --- Django: ``class X(models.Model)``; ``Meta.db_table``; an abstract or proxy model has no table of its own -------
_DJANGO_DB_BINDING = Binding(imports=("django.db",))


def _meta(assignment: dict[str, Any]) -> dict[str, Any]:
    return {
        "has": {
            "field": "body",
            "has": {"kind": "class_definition", "all": [{"has": {"field": "name", "regex": "^Meta$"}}, assignment]},
        }
    }


_DJANGO_MODEL = [
    {"has": {"field": "superclasses", "has": {"regex": "^((django\\.db\\.)?models\\.)?Model$"}}},
    {"not": _meta(_assigns("^(abstract|proxy)$", {"regex": "^True$"}))},
]
_DB_TABLE = _meta(_assigns("^db_table$", {"pattern": "$TABLE"}))
_HAS_DB_TABLE = _meta(_assigns("^db_table$", {"regex": "."}))
# A field is a column; a ``ManyToManyField`` (a join table) and a ``GenericForeignKey`` are not.
_DJANGO_COLUMN = _statement(
    {"has": {"field": "left", "kind": "identifier"}},
    {
        "has": {
            "field": "right",
            **_calls("^(\\w+\\.)*\\w*(Field|ForeignKey)$"),
            "not": {"has": {"field": "function", "regex": "(ManyToManyField|GenericForeignKey)$"}},
        }
    },
)


def _django_column_name(capture: str) -> dict[str, Any]:
    db_column = _keyword("db_column", {"kind": "string", "pattern": f"${capture}"})
    return _attribute_or(capture, {"has": {"field": "right", "kind": "call", **db_column}})


_DJANGO_COLUMNS = _columns("body", _DJANGO_COLUMN, _django_column_name, "class_definition")

DJANGO_TABLE = _db_model(
    "django.table",
    _DJANGO_DB_BINDING,
    _class(*_DJANGO_MODEL, _DB_TABLE, *_DJANGO_COLUMNS),
    "table",
    "django.model",
)
# Without ``db_table`` the table is ``<app label>_<model name>``, the app label from another file (``apps.py``).
DJANGO_ENTITY = _db_model(
    "django.entity",
    _DJANGO_DB_BINDING,
    _class(*_DJANGO_MODEL, {"not": _HAS_DB_TABLE}, *_DJANGO_COLUMNS),
    "entity",
    "django.model",
)
DJANGO_APP_LABEL_TABLE = _db_model(
    "django.app_label_table",
    _DJANGO_DB_BINDING,
    _class(*_DJANGO_MODEL, {"not": _HAS_DB_TABLE}, *_DJANGO_COLUMNS),
    "default_table",
    "django.model",
)

_HTTP_METHODS = {name: name.upper() for name in ("get", "head", "post", "put", "patch", "delete", "options", "trace")}
_HTTP_METHODS.update((name, name) for name in tuple(_HTTP_METHODS.values()))


def _http_argument(position: int, key: str, name: str) -> dict[str, Any]:
    capture = {"pattern": f"${name}"}
    return {
        "any": [
            _keyword(key, capture),
            {
                "has": {
                    "field": "arguments",
                    "has": {
                        "nthChild": position,
                        "not": {"kind": "keyword_argument"},
                        **capture,
                    },
                }
            },
        ]
    }


def _python_http_receiver(package: str, factories: tuple[str, ...], method: str, capture: str) -> dict[str, Any]:
    constructors = r"^(?:" + package + r"\.)?(?:" + "|".join(factories) + r")$"
    receiver = {
        "any": [
            {"regex": f"^{package}$"},
            _calls(constructors),
            {
                "all": [
                    {"pattern": "$R"},
                    {
                        "inside": {
                            "stopBy": "end",
                            "kind": "module",
                            "has": {
                                "stopBy": "end",
                                "kind": "assignment",
                                "all": [
                                    {"has": {"field": "left", "pattern": "$R"}},
                                    {"has": {"field": "right", **_calls(constructors)}},
                                ],
                            },
                        }
                    },
                ]
            },
        ]
    }
    attr: dict[str, Any] = {"field": "attribute", "regex": method}
    if capture:
        attr["pattern"] = f"${capture}"
    return {
        "has": {
            "field": "function",
            "kind": "attribute",
            "all": [
                {"has": attr},
                {"has": {"field": "object", **receiver}},
            ],
        }
    }


def _python_http_rule(package: str, factories: tuple[str, ...]) -> dict[str, Any]:
    method = r"^(?:" + "|".join(name for name in _HTTP_METHODS if name.islower()) + ")$"
    return {
        "kind": "call",
        "any": [
            {"all": [_python_http_receiver(package, factories, method, "METHOD"), _http_argument(1, "url", "URL")]},
            {
                "all": [
                    _python_http_receiver(package, factories, "^request$", ""),
                    _http_argument(1, "method", "METHOD"),
                    _http_argument(2, "url", "URL"),
                ]
            },
        ],
    }


def _python_http_model(
    model_id: str, package: str, rule: dict[str, Any], prefix: Prefix | None = None, default: str = ""
) -> FrameworkModel:
    derivation = ("template_path", "verb_table")
    defaults = {"METHOD": default} if default else {}
    if defaults:
        derivation += ("documented_default",)
    if prefix:
        derivation += ("path_join",)
    return FrameworkModel(
        model_id=model_id,
        framework="client",
        languages=LANGUAGES,
        binding=Binding(imports=(package,)),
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
        doc_key=model_id,
        required=("URL",),
        derivation=derivation,
        verb_table=_HTTP_METHODS,
        defaults=defaults,
        prefix=prefix,
        receiver="R" if prefix else "",
    )


REQUESTS_HTTP = _python_http_model(
    "requests.call",
    "requests",
    _python_http_rule("requests", ("Session",)),
)
HTTPX_HTTP = _python_http_model(
    "httpx.call",
    "httpx",
    _python_http_rule("httpx", ("Client", "AsyncClient")),
    Prefix(
        rules=(
            {
                "rule": {
                    "kind": "assignment",
                    "all": [
                        {"has": {"field": "left", "pattern": "$R"}},
                        {
                            "has": {
                                "field": "right",
                                **_calls(
                                    r"^(?:httpx\.)?(?:Client|AsyncClient)$",
                                    _keyword("base_url", {"pattern": "$PREFIX"}),
                                ),
                            }
                        },
                    ],
                }
            },
        ),
        receiver="R",
    ),
)
_URLLIB_REQUEST = r"^(?:(?:urllib\.)?request\.)?Request$"
URLLIB_HTTP = _python_http_model(
    "urllib.call",
    "urllib.request",
    {
        "any": [
            _calls(
                _URLLIB_REQUEST,
                _http_argument(1, "url", "URL"),
                {
                    "any": [
                        _keyword("method", {"pattern": "$METHOD"}),
                        {"kind": "call"},
                    ]
                },
            ),
            _calls(
                r"^(?:(?:urllib\.)?request\.)?urlopen$",
                _http_argument(1, "url", "URL"),
                {"not": {"has": {"field": "arguments", "has": {"nthChild": 1, **_calls(_URLLIB_REQUEST)}}}},
            ),
        ]
    },
    default="GET",
)


AUTH_FRAMEWORK = "auth"
ACCESS_CONTROL = "access_control"
_AUTH_TOKENS = (AUTHORIZATION, ACCESS_CONTROL)

_FASTAPI_SCHEMES = (
    "OAuth2PasswordBearer",
    "OAuth2AuthorizationCodeBearer",
    "HTTPBearer",
    "HTTPBasic",
    "APIKeyHeader",
    "APIKeyQuery",
    "APIKeyCookie",
    "OpenIdConnect",
)
_FASTAPI_SCHEME_CALL = _call_to(r"^(?:fastapi\.security\.)?(?:" + "|".join(_FASTAPI_SCHEMES) + ")$")


def _dep_call(arg: dict[str, Any]) -> dict[str, Any]:
    """A ``Depends(arg)`` or ``Security(arg)`` call (positional or ``dependency=arg``)."""
    return {
        "kind": "call",
        "all": [
            {"has": {"field": "function", "regex": r"^(?:fastapi\.)?(?:Depends|Security)$"}},
            {
                "has": {
                    "field": "arguments",
                    "any": [
                        {"has": {"nthChild": 1, "not": {"kind": "keyword_argument"}, **arg}},
                        {
                            "has": {
                                "kind": "keyword_argument",
                                "all": [
                                    {"has": {"field": "name", "regex": "^dependency$"}},
                                    {"has": {"field": "value", **arg}},
                                ],
                            }
                        },
                    ],
                }
            },
        ],
    }


_SCHEME_VAR_REF: dict[str, Any] = {
    "kind": "identifier",
    "pattern": "$SCHEME",
    "inside": {
        "stopBy": "end",
        "kind": "module",
        "has": {
            "stopBy": "end",
            "kind": "assignment",
            "all": [
                {"has": {"field": "left", "pattern": "$SCHEME"}},
                {"has": {"field": "right", **_FASTAPI_SCHEME_CALL}},
            ],
        },
    },
}
_DIRECT_SECURITY_DEP = _dep_call({"any": [_FASTAPI_SCHEME_CALL, _SCHEME_VAR_REF]})
_HELPER_SECURITY_DEP = _dep_call(
    {
        "kind": "identifier",
        "pattern": "$HELPER",
        "inside": {
            "stopBy": "end",
            "kind": "module",
            "has": {
                "stopBy": "end",
                "kind": "function_definition",
                "all": [
                    {"has": {"field": "name", "pattern": "$HELPER"}},
                    {"has": {"field": "parameters", "has": {"stopBy": "end", **_DIRECT_SECURITY_DEP}}},
                ],
            },
        },
    }
)
_SECURITY_DEP: dict[str, Any] = {"any": [_DIRECT_SECURITY_DEP, _HELPER_SECURITY_DEP]}
_DEPENDENCIES_KWARG: dict[str, Any] = {
    "kind": "keyword_argument",
    "all": [
        {"has": {"field": "name", "regex": "^dependencies$"}},
        {"has": {"field": "value", "has": {"stopBy": "end", **_SECURITY_DEP}}},
    ],
}

FASTAPI_SECURITY = FrameworkModel(
    model_id="fastapi.security",
    framework=AUTH_FRAMEWORK,
    languages=LANGUAGES,
    binding=Binding(imports=("fastapi.security",)),
    rule={
        "rule": {
            "any": [
                {
                    "kind": "decorated_definition",
                    "has": {
                        "field": "definition",
                        "has": {"field": "parameters", "has": {"stopBy": "end", **_SECURITY_DEP}},
                    },
                },
                {
                    "kind": "decorated_definition",
                    "has": {
                        "kind": "decorator",
                        "has": {"kind": "call", "has": {"field": "arguments", "has": _DEPENDENCIES_KWARG}},
                    },
                },
                {
                    "kind": "assignment",
                    "all": [
                        {"has": {"field": "left", "pattern": "$R"}},
                        {
                            "has": {
                                "field": "right",
                                **_call_to(r"^(?:fastapi\.)?(?:APIRouter|FastAPI)$"),
                                "has": {"field": "arguments", "has": _DEPENDENCIES_KWARG},
                            }
                        },
                    ],
                },
                {
                    "kind": "call",
                    "all": [
                        {
                            "has": {
                                "field": "function",
                                "kind": "attribute",
                                "has": {"field": "attribute", "regex": "^include_router$"},
                            }
                        },
                        {"has": {"field": "arguments", "has": {"nthChild": 1, "pattern": "$R"}}},
                        {"has": {"field": "arguments", "has": _DEPENDENCIES_KWARG}},
                    ],
                },
            ]
        }
    },
    emit=Emit(kind="augment", augment=_AUTH_TOKENS),
    doc_key="fastapi.security",
    receiver="R",
)


MODELS: tuple[FrameworkModel, ...] = (
    FASTAPI_ROUTE,
    FASTAPI_API_ROUTE,
    FLASK_ROUTE,
    FLASK_METHOD_ROUTE,
    FLASK_ADD_URL_RULE,
    DJANGO_URLCONF,
    SQLALCHEMY_TABLE,
    SQLALCHEMY_DECLARATIVE,
    SQLMODEL_TABLE,
    SQLMODEL_DEFAULT_TABLE,
    FLASK_SQLALCHEMY_TABLE,
    FLASK_SQLALCHEMY_ENTITY,
    FLASK_SQLALCHEMY_SNAKE_CASE_TABLE,
    DJANGO_TABLE,
    DJANGO_ENTITY,
    DJANGO_APP_LABEL_TABLE,
    REQUESTS_HTTP,
    HTTPX_HTTP,
    URLLIB_HTTP,
    FASTAPI_SECURITY,
)

__all__ = ["DB_FRAMEWORK", "FRAMEWORK", "LANGUAGES", "MAX_COLUMNS", "MODELS"]
