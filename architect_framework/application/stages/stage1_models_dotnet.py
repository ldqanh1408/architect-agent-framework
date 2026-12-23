"""C# endpoint models (P06-68, SPEC_25 S25.64): ASP.NET Core controllers and minimal APIs, ASP.NET attribute routing.

Each model is data for the engine in ``stage1_bindings``.

- ASP.NET Core controllers are bound by ``using Microsoft.AspNetCore.Mvc`` or, in the classes that extend it,
  ``ControllerBase``. The class ``[Route]`` is the same-file prefix of its actions; an action template that starts with
  ``/`` or ``~/`` drops it. An action is read from ``[HttpGet]`` .. ``[HttpOptions]`` (the template of the verb
  attribute, else of the action's ``[Route]``), from ``[Route]`` alone (every method) and from ``[AcceptVerbs]`` (one
  item per verb). The tokens ``[controller]``, ``[action]`` and ``[area]`` are kept as the source writes them: the
  engine replaces with fixed text only, and a token stands for a class or method name.
- A controller class without any attribute route is routed by a conventional route (``MapControllerRoute``) that
  lives in another file and is not read: it is one undecided ``controller`` item with ``inbound_port`` as a candidate.
- Minimal APIs: ``MapGet`` .. ``MapPatch``, ``Map`` and ``MapMethods`` on a file that names ``WebApplication``,
  ``IEndpointRouteBuilder`` or ``RouteGroupBuilder`` (Web SDK implicit usings, no ``using`` needed). CodeGraph 1.6.5
  records no reference for the top-level statements of ``Program.cs``, so a file named ``Program.cs`` binds too, and
  the rule itself asks for one of those names in the file. ``var g = x.MapGroup(P)`` prefixes the routes of ``g``
  (two group levels); a group passed in as a parameter, or a ``MapGroup(...)`` call chained in place, is not joined.
- ASP.NET (``System.Web.Http`` / ``System.Web.Mvc``, or ``ApiController``): ``[RoutePrefix]`` and ``[Route]``, ``~/``
  drops the prefix; an action without a verb attribute answers every method. A controller without attribute routes
  is undecided, as above.

Persistence models (P06-70, SPEC_25 S25.66, family ``db_dotnet``) follow table-name rule T:

- EF Core (``using Microsoft.EntityFrameworkCore``): a ``DbSet<T> Name`` property of a ``DbContext`` /
  ``IdentityDbContext`` class is the decided table ``Name`` (T.2, the property name as written), unless the same
  file maps ``T`` with ``modelBuilder.Entity<T>().ToTable("x")``: then the table is ``x`` (T.1);
- ``[Table("x")]`` (``using System.ComponentModel.DataAnnotations.Schema``) is the decided table ``x`` (T.1); its
  columns are the properties with a setter in source order, ``[Column("c")]`` in place of the property name, without
  ``static`` and ``[NotMapped]`` ones (at most ``MAX_COLUMNS``);
- EF6 (``using System.Data.Entity``): the table of a ``DbSet<T>`` is the pluralised name of ``T``, so it is an
  undecided ``table`` named ``T`` as written, ``persistence_requirement`` its candidate token.

Not read: ``OnModelCreating`` or ``IEntityTypeConfiguration`` in another file, a ``ToTable`` call other than
``Entity<T>().ToTable("x")``, the columns of an entity mapped only by a ``DbSet``.
"""

from __future__ import annotations

from typing import Any

from .stage1_models import Binding, Emit, FrameworkModel, Prefix
from .stage1_parsers_base import AUTHORIZATION, DOMAIN_ENTITY, INBOUND_PORT, OUTBOUND_CALL, PERSISTENCE

FRAMEWORK = "web_dotnet"
DB_FRAMEWORK = "db_dotnet"
LANGUAGES = frozenset({"csharp"})
MAX_COLUMNS = 32
COLUMNS = tuple(f"C{n}" for n in range(1, MAX_COLUMNS + 1))

_METHODS = ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS")
HTTP_ATTRIBUTE_VERBS = {
    **{f"Http{m.capitalize()}": m for m in _METHODS},
    **{m: m for m in _METHODS},  # an [AcceptVerbs("GET", ...)] argument
    "ANY": "ANY",
}
MINIMAL_VERBS = {
    "MapGet": "GET",
    "MapPost": "POST",
    "MapPut": "PUT",
    "MapDelete": "DELETE",
    "MapPatch": "PATCH",
    "Map": "ANY",
    **{m: m for m in _METHODS},  # a MapMethods(..., new[] { "PUT" }, ...) element
}
_HTTP = "^Http(Get|Head|Post|Put|Patch|Delete|Options)$"
_NAMED_ARGUMENT = "^\\w+\\s*[=:]"
_FN = {"has": {"field": "name", "pattern": "$FN"}}


def _attribute(names: str, *rules: dict[str, Any], capture: str = "") -> dict[str, Any]:
    """An attribute list holding an attribute named one of ``names`` (a regex) that meets ``rules``."""
    name: dict[str, Any] = {"field": "name", "regex": names, **({"pattern": f"${capture}"} if capture else {})}
    return {"has": {"kind": "attribute_list", "has": {"kind": "attribute", "all": [{"has": name}, *rules]}}}


def _template(capture: str) -> dict[str, Any]:
    """The first, unnamed attribute argument, captured as ``$capture``."""
    return {
        "has": {
            "kind": "attribute_argument_list",
            "has": {
                "kind": "attribute_argument",
                "nthChild": 1,
                "not": {"regex": _NAMED_ARGUMENT},
                "has": {"nthChild": 1, "pattern": f"${capture}"},
            },
        }
    }


def _method(*rules: dict[str, Any]) -> dict[str, Any]:
    return {"kind": "method_declaration", "all": [_FN, *rules]}


def _class_prefix(attribute: str) -> Prefix:
    return Prefix(
        rules=({"rule": {"kind": "class_declaration", **_attribute(attribute, _template("PREFIX"))}},),
        reset_markers=("~/", "/") if attribute == "^Route$" else ("~/",),
    )


def _conventional(bases: str, routing: str, routed_action: dict[str, Any]) -> dict[str, Any]:
    """A concrete class that extends one of ``bases``, carries no attribute named ``routing`` and has no action that
    meets ``routed_action`` (an attribute route)."""
    return {
        "rule": {
            "kind": "class_declaration",
            "all": [
                {"has": {"field": "name", "pattern": "$ROUTE"}},
                {"has": {"kind": "base_list", "has": {"regex": bases}}},
                {"not": {"has": {"kind": "modifier", "regex": "^abstract$"}}},
                {"not": _attribute(routing)},
                {"not": {"has": {"field": "body", "has": {"kind": "method_declaration", **routed_action}}}},
            ],
        }
    }


# --- ASP.NET Core controllers --------------------------------------------------------------------------------------
_CORE_BINDING = Binding(imports=("Microsoft.AspNetCore.Mvc",), superclasses=("ControllerBase",))
_ACCEPT_VERBS = {
    "kind": "string_literal",
    "pattern": "$VERB",
    "inside": {
        "kind": "attribute_argument",
        "not": {"regex": _NAMED_ARGUMENT},
        "inside": {
            "kind": "attribute_argument_list",
            "inside": {
                "kind": "attribute",
                "all": [
                    {"has": {"field": "name", "regex": "^AcceptVerbs$"}},
                    {
                        "any": [
                            {
                                "has": {
                                    "kind": "attribute_argument_list",
                                    "has": {
                                        "kind": "attribute_argument",
                                        "regex": "^Route\\s*=",
                                        "has": {"nthChild": 2, "pattern": "$PATH"},
                                    },
                                }
                            },
                            {"kind": "attribute"},
                        ]
                    },
                ],
                "inside": {
                    "kind": "attribute_list",
                    "inside": _method(
                        {"any": [_attribute("^Route$", _template("PATH")), {"kind": "method_declaration"}]}
                    ),
                },
            },
        },
    },
}

ASPNETCORE_CONTROLLER = FrameworkModel(
    model_id="aspnetcore.controller",
    framework=FRAMEWORK,
    languages=LANGUAGES,
    binding=_CORE_BINDING,
    rule={
        "rule": {
            "any": [
                # [HttpX("t")], or [HttpX] with the action's [Route("t")] or the controller's [Route]; a bare [HttpX]
                # in a controller without [Route] constrains a conventional route
                _method(
                    _attribute(_HTTP, capture="VERB"),
                    {
                        "any": [
                            _attribute(_HTTP, _template("PATH")),
                            _attribute("^Route$", _template("PATH")),
                            {"inside": {"stopBy": "end", "kind": "class_declaration", **_attribute("^Route$")}},
                        ]
                    },
                ),
                # [Route("t")] alone: every method
                _method(
                    _attribute("^Route$", _template("PATH")),
                    {"not": _attribute("^(Http(Get|Head|Post|Put|Patch|Delete|Options)|AcceptVerbs)$")},
                ),
                # [AcceptVerbs("GET", "HEAD", Route = "t")]: one match per verb
                _ACCEPT_VERBS,
            ]
        }
    },
    emit=Emit(
        kind="endpoint",
        name="{verb} {path}",
        tokens=(INBOUND_PORT,),
        path="PATH",
        verb_capture="VERB",
        declaration="FN",
    ),
    derivation=("verb_table", "path_join", "documented_default"),
    doc_key="aspnetcore.controller",
    required=("PATH",),
    prefix=_class_prefix("^Route$"),
    verb_table=HTTP_ATTRIBUTE_VERBS,
    defaults={"PATH": "", "VERB": "ANY"},
)

ASPNETCORE_CONVENTIONAL = FrameworkModel(
    model_id="aspnetcore.conventional",
    framework=FRAMEWORK,
    languages=LANGUAGES,
    binding=_CORE_BINDING,
    # The route is the conventional one of another file: the class name stands where a literal route would.
    rule=_conventional(
        "^(Controller|ControllerBase)$",
        "^Route$",
        {"any": [_attribute("^Route$"), _attribute(_HTTP, _template("T")), _attribute("^AcceptVerbs$")]},
    ),
    emit=Emit(kind="controller", name="{ROUTE}", tokens=(INBOUND_PORT,), declaration="ROUTE"),
    doc_key="aspnetcore.conventional",
    required=("ROUTE",),
)

# --- ASP.NET Core minimal APIs -------------------------------------------------------------------------------------
_HOST_TYPES = ("WebApplication", "IEndpointRouteBuilder", "RouteGroupBuilder")
_IN_HOST_FILE = {
    "inside": {
        "stopBy": "end",
        "kind": "compilation_unit",
        "has": {"stopBy": "end", "kind": "identifier", "regex": "^(" + "|".join(_HOST_TYPES) + ")$"},
    }
}


def _map_call(names: str, verb: str = "") -> dict[str, Any]:
    """An invocation ``$R.<name>(...)`` with ``name`` one of ``names`` (captured as ``$<verb>`` when given)."""
    name: dict[str, Any] = {"field": "name", "regex": names, **({"pattern": f"${verb}"} if verb else {})}
    return {
        "has": {
            "field": "function",
            "kind": "member_access_expression",
            "all": [{"has": {"field": "expression", "pattern": "$R"}}, {"has": name}],
        }
    }


def _argument(n: int, capture: str = "") -> dict[str, Any]:
    argument: dict[str, Any] = {"kind": "argument", "nthChild": n}
    if capture:
        argument["has"] = {"nthChild": 1, "pattern": f"${capture}"}
    return {"has": {"field": "arguments", "has": argument}}


def _group(name: str, prefix: str) -> dict[str, Any]:
    """``var <name> = <x>.MapGroup(<prefix>)`` (``prefix`` empty: any argument)."""
    return {
        "kind": "variable_declarator",
        "all": [
            {"has": {"field": "name", "pattern": f"${name}"}},
            {
                "has": {
                    "stopBy": "end",
                    "kind": "invocation_expression",
                    "all": [_map_call("^MapGroup$"), _argument(1, prefix)] if prefix else [_map_call("^MapGroup$")],
                }
            },
        ],
    }


ASPNETCORE_MINIMAL = FrameworkModel(
    model_id="aspnetcore.minimal",
    framework=FRAMEWORK,
    languages=LANGUAGES,
    binding=Binding(implicit_types=_HOST_TYPES, path_globs=("Program.cs", "*/Program.cs")),
    rule={
        "rule": {
            "any": [
                {
                    "kind": "invocation_expression",
                    "all": [
                        _map_call("^Map(Get|Post|Put|Delete|Patch)?$", "VERB"),
                        _argument(1, "PATH"),
                        _argument(2),  # a handler
                        _IN_HOST_FILE,
                    ],
                },
                # MapMethods(pattern, new[] { "PUT", "PATCH" }, handler): one match per method
                {
                    "kind": "string_literal",
                    "pattern": "$VERB",
                    "inside": {
                        "kind": "initializer_expression",
                        "inside": {
                            "any": [
                                {"kind": "implicit_array_creation_expression"},
                                {"kind": "array_creation_expression"},
                            ],
                            "inside": {
                                "kind": "argument",
                                "nthChild": 2,
                                "inside": {
                                    "kind": "argument_list",
                                    "inside": {
                                        "kind": "invocation_expression",
                                        "all": [_map_call("^MapMethods$"), _argument(1, "PATH"), _IN_HOST_FILE],
                                    },
                                },
                            },
                        },
                    },
                },
            ]
        }
    },
    emit=Emit(kind="endpoint", name="{verb} {path}", tokens=(INBOUND_PORT,), path="PATH", verb_capture="VERB"),
    derivation=("verb_table", "path_join"),
    doc_key="aspnetcore.minimal",
    required=("PATH",),
    receiver="R",
    # The groups of a receiver, outermost first: the group its own group was made from (declared before it), then its
    # own ``MapGroup`` prefix.
    prefix=Prefix(
        rules=(
            {
                "rule": {
                    "all": [
                        _group("V", "PREFIX"),
                        {
                            "inside": {
                                "stopBy": "end",
                                "kind": "compilation_unit",
                                "has": {
                                    "stopBy": "end",
                                    "kind": "variable_declarator",
                                    "all": [
                                        {"has": {"field": "name", "pattern": "$G"}},
                                        {
                                            "has": {
                                                "stopBy": "end",
                                                "kind": "invocation_expression",
                                                "has": {
                                                    "field": "function",
                                                    "kind": "member_access_expression",
                                                    "all": [
                                                        {"has": {"field": "expression", "pattern": "$V"}},
                                                        {"has": {"field": "name", "regex": "^MapGroup$"}},
                                                    ],
                                                },
                                            }
                                        },
                                    ],
                                },
                            }
                        },
                    ]
                }
            },
            {"rule": _group("G", "PREFIX")},
        ),
        receiver="G",
    ),
    verb_table=MINIMAL_VERBS,
)

# --- ASP.NET (System.Web) ------------------------------------------------------------------------------------------
_ASPNET_BINDING = Binding(imports=("System.Web.Http", "System.Web.Mvc"), superclasses=("ApiController",))

ASPNET_ATTRIBUTE_ROUTING = FrameworkModel(
    model_id="aspnet.attribute_routing",
    framework=FRAMEWORK,
    languages=LANGUAGES,
    binding=_ASPNET_BINDING,
    rule={
        "rule": _method(
            _attribute("^Route$", _template("PATH")),
            {"any": [_attribute(_HTTP, capture="VERB"), {"kind": "method_declaration"}]},
        )
    },
    emit=Emit(
        kind="endpoint",
        name="{verb} {path}",
        tokens=(INBOUND_PORT,),
        path="PATH",
        verb_capture="VERB",
        declaration="FN",
    ),
    derivation=("verb_table", "path_join", "documented_default"),
    doc_key="aspnet.attribute_routing",
    required=("PATH",),
    prefix=_class_prefix("^RoutePrefix$"),
    verb_table=HTTP_ATTRIBUTE_VERBS,
    defaults={"VERB": "ANY"},
)

ASPNET_CONVENTIONAL = FrameworkModel(
    model_id="aspnet.conventional",
    framework=FRAMEWORK,
    languages=LANGUAGES,
    binding=_ASPNET_BINDING,
    rule=_conventional("^(ApiController|Controller)$", "^(Route|RoutePrefix)$", _attribute("^Route$")),
    emit=Emit(kind="controller", name="{ROUTE}", tokens=(INBOUND_PORT,), declaration="ROUTE"),
    doc_key="aspnet.conventional",
    required=("ROUTE",),
)

# --- Persistence (db_dotnet) ---------------------------------------------------------------------------------------
_EF_CORE_BINDING = Binding(imports=("Microsoft.EntityFrameworkCore",))
_DB_SET = {
    "kind": "property_declaration",
    "all": [
        {
            "has": {
                "field": "type",
                "kind": "generic_name",
                "all": [
                    {"regex": "^DbSet<"},
                    {"has": {"kind": "type_argument_list", "has": {"nthChild": 1, "pattern": "$T"}}},
                ],
            }
        },
        {"has": {"field": "name", "pattern": "$NAME"}},
        {
            "inside": {
                "kind": "declaration_list",
                "inside": {
                    "kind": "class_declaration",
                    "has": {"kind": "base_list", "has": {"regex": "^(\\w+\\.)*(DbContext|IdentityDbContext)(<|$)"}},
                },
            }
        },
    ],
}


def _maps_to_table(entity: str, table: str = "") -> dict[str, Any]:
    """A call ``<builder>.Entity<$entity>().ToTable(...)``, its first argument captured as ``$table`` when given."""
    rules: list[dict[str, Any]] = [
        {
            "has": {
                "field": "function",
                "kind": "member_access_expression",
                "all": [
                    {"has": {"field": "name", "regex": "^ToTable$"}},
                    {
                        "has": {
                            "field": "expression",
                            "kind": "invocation_expression",
                            "has": {
                                "field": "function",
                                "kind": "member_access_expression",
                                "has": {
                                    "field": "name",
                                    "kind": "generic_name",
                                    "all": [
                                        {"regex": "^Entity<"},
                                        {
                                            "has": {
                                                "kind": "type_argument_list",
                                                "has": {"nthChild": 1, "pattern": f"${entity}"},
                                            }
                                        },
                                    ],
                                },
                            },
                        }
                    },
                ],
            }
        }
    ]
    if table:
        rules.append(
            {"has": {"field": "arguments", "has": {"nthChild": 1, "has": {"nthChild": 1, "pattern": f"${table}"}}}}
        )
    return {"kind": "invocation_expression", "all": rules}


EFCORE_DBSET = FrameworkModel(
    model_id="efcore.dbset",
    framework=DB_FRAMEWORK,
    languages=LANGUAGES,
    binding=_EF_CORE_BINDING,
    rule={
        "rule": {
            "all": [
                _DB_SET,
                {
                    "not": {
                        "inside": {
                            "stopBy": "end",
                            "kind": "compilation_unit",
                            "has": {"stopBy": "end", **_maps_to_table("T")},
                        }
                    }
                },
            ]
        }
    },
    emit=Emit(kind="table", name="{NAME}", tokens=(PERSISTENCE, DOMAIN_ENTITY), declaration="NAME"),
    doc_key="efcore.table_name",
)

EFCORE_TO_TABLE = FrameworkModel(
    model_id="efcore.to_table",
    framework=DB_FRAMEWORK,
    languages=LANGUAGES,
    binding=_EF_CORE_BINDING,
    rule={"rule": _maps_to_table("ENTITY", "TABLE")},
    emit=Emit(kind="table", name="{TABLE}", tokens=(PERSISTENCE, DOMAIN_ENTITY)),
    doc_key="efcore.table_name",
    required=("TABLE",),
)

# ``[Table("x")]``: the columns are the properties with a setter, ``[Column("c")]`` naming one.
_MAPPED_PROPERTY = {
    "kind": "property_declaration",
    "all": [
        {"has": {"kind": "accessor_list", "regex": "\\b(set|init)\\b"}},
        {"not": {"has": {"kind": "modifier", "regex": "^static$"}}},
        {"not": _attribute("^NotMapped$")},
    ],
}


def _column_name(capture: str) -> dict[str, Any]:
    return {"any": [_attribute("^Column$", _template(capture)), {"has": {"field": "name", "pattern": f"${capture}"}}]}


EFCORE_TABLE_ATTRIBUTE = FrameworkModel(
    model_id="efcore.table_attribute",
    framework=DB_FRAMEWORK,
    languages=LANGUAGES,
    binding=Binding(imports=("System.ComponentModel.DataAnnotations.Schema",)),
    rule={
        "rule": {
            "kind": "class_declaration",
            "all": [
                {"has": {"field": "name", "pattern": "$NAME"}},
                _attribute("^Table$", _template("TABLE")),
                *[
                    {
                        "any": [
                            {
                                "has": {
                                    "field": "body",
                                    "has": {
                                        "all": [
                                            _MAPPED_PROPERTY,
                                            {"nthChild": {"position": n, "ofRule": _MAPPED_PROPERTY}},
                                            _column_name(c),
                                        ]
                                    },
                                }
                            },
                            {"kind": "class_declaration"},
                        ]
                    }
                    for n, c in enumerate(COLUMNS, 1)
                ],
            ],
        }
    },
    emit=Emit(kind="table", name="{TABLE}", tokens=(PERSISTENCE, DOMAIN_ENTITY), members=COLUMNS, declaration="NAME"),
    doc_key="efcore.table_attribute",
    required=("TABLE",),
)

# EF6 names the table of ``DbSet<T>`` by pluralising ``T``: the rule never captures ``$TABLE``, so the table is
# undecided ("TABLE is absent") with its candidate token.
EF6_PLURALISED_TABLE = FrameworkModel(
    model_id="ef6.pluralised_table",
    framework=DB_FRAMEWORK,
    languages=LANGUAGES,
    binding=Binding(imports=("System.Data.Entity",)),
    rule={"rule": _DB_SET},
    emit=Emit(kind="table", name="{T}", tokens=(PERSISTENCE,), declaration="T"),
    doc_key="ef6.table_name",
    required=("TABLE",),
)

_HTTPCLIENT_TYPE = r"^(?:System\.Net\.Http\.)?HttpClient$"
_HTTP_FACTORY_TYPE = r"^(?:System\.Net\.Http\.)?IHttpClientFactory$"
_HTTPCLIENT_METHODS = {
    "GetAsync": "GET",
    "GetByteArrayAsync": "GET",
    "GetStreamAsync": "GET",
    "GetStringAsync": "GET",
    "PostAsync": "POST",
    "PutAsync": "PUT",
    "PatchAsync": "PATCH",
    "DeleteAsync": "DELETE",
    **{m: m.upper() for m in ("Get", "Head", "Post", "Put", "Patch", "Delete", "Options", "Trace")},
    **{m: m for m in ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE")},
}


def _http_argument(position: int, value: dict[str, Any]) -> dict[str, Any]:
    return {
        "has": {
            "field": "arguments",
            "has": {
                "kind": "argument",
                "nthChild": position,
                "has": {"nthChild": 1, **value},
            },
        }
    }


def _http_construct(type_name: str, *rules: dict[str, Any]) -> dict[str, Any]:
    return {"kind": "object_creation_expression", "all": [{"has": {"field": "type", "regex": type_name}}, *rules]}


def _http_uri(capture: str) -> dict[str, Any]:
    return _http_construct(r"^(?:System\.)?Uri$", _http_argument(1, {"pattern": f"${capture}"}))


def _http_url(capture: str) -> dict[str, Any]:
    return {"any": [_http_uri(capture), {"pattern": f"${capture}"}]}


def _http_member(receiver: dict[str, Any], name: dict[str, Any]) -> dict[str, Any]:
    return {
        "kind": "member_access_expression",
        "all": [
            {"has": {"field": "expression", **receiver}},
            {"has": {"field": "name", **name}},
        ],
    }


def _http_declaration(name: str, type_name: str) -> dict[str, Any]:
    return {
        "any": [
            {
                "kind": "parameter",
                "all": [
                    {"has": {"field": "name", "pattern": f"${name}"}},
                    {"has": {"field": "type", "regex": type_name}},
                ],
            },
            {
                "kind": "variable_declaration",
                "all": [
                    {"has": {"field": "type", "regex": type_name}},
                    {"has": {"kind": "variable_declarator", "has": {"field": "name", "pattern": f"${name}"}}},
                ],
            },
        ]
    }


def _http_in_file(*declarations: dict[str, Any]) -> dict[str, Any]:
    return {
        "inside": {
            "stopBy": "end",
            "kind": "compilation_unit",
            "has": {
                "stopBy": "end",
                "any": list(declarations),
            },
        }
    }


_CREATE_CLIENT = {
    "kind": "invocation_expression",
    "has": {
        "field": "function",
        **_http_member({"pattern": "$FACTORY"}, {"regex": "^CreateClient$"}),
    },
    "all": [_http_in_file(_http_declaration("FACTORY", _HTTP_FACTORY_TYPE))],
}
_HTTPCLIENT_VALUE = {"any": [_http_construct(_HTTPCLIENT_TYPE), _CREATE_CLIENT]}
_HTTPCLIENT_RECEIVER = {
    "all": [
        {"pattern": "$R"},
        {
            "any": [
                _HTTPCLIENT_VALUE,
                _http_in_file(
                    _http_declaration("R", _HTTPCLIENT_TYPE),
                    {
                        "kind": "variable_declarator",
                        "all": [
                            {"has": {"field": "name", "pattern": "$R"}},
                            {"has": _HTTPCLIENT_VALUE},
                        ],
                    },
                ),
            ]
        },
    ]
}


def _base_address(left: dict[str, Any]) -> dict[str, Any]:
    return {
        "kind": "assignment_expression",
        "all": [
            {"has": {"field": "left", **left}},
            {"has": {"field": "right", **_http_url("PREFIX")}},
        ],
    }


_HTTPCLIENT_PREFIX = Prefix(
    rules=(
        {"rule": _base_address(_http_member({"pattern": "$R"}, {"regex": "^BaseAddress$"}))},
        {
            "rule": {
                "kind": "variable_declarator",
                "all": [
                    {"has": {"field": "name", "pattern": "$R"}},
                    {
                        "has": _http_construct(
                            _HTTPCLIENT_TYPE,
                            {
                                "has": {
                                    "kind": "initializer_expression",
                                    "has": _base_address({"regex": "^BaseAddress$"}),
                                }
                            },
                        )
                    },
                ],
            }
        },
    ),
    receiver="R",
    reset_markers=("/",),
)
_REQUEST_METHOD = {
    "any": [
        _http_member({"regex": r"^(?:System\.Net\.Http\.)?HttpMethod$"}, {"pattern": "$METHOD"}),
        {"pattern": "$METHOD"},
    ]
}
_REQUEST_MESSAGE = _http_construct(
    r"^(?:System\.Net\.Http\.)?HttpRequestMessage$",
    _http_argument(1, _REQUEST_METHOD),
    _http_argument(2, _http_url("URL")),
)

DOTNET_HTTP = FrameworkModel(
    model_id="dotnet.httpclient",
    framework="client",
    languages=LANGUAGES,
    binding=Binding(imports=("System.Net.Http",), implicit_types=("HttpClient", "IHttpClientFactory")),
    rule={
        "rule": {
            "kind": "invocation_expression",
            "any": [
                {
                    "all": [
                        {
                            "has": {
                                "field": "function",
                                **_http_member(
                                    _HTTPCLIENT_RECEIVER,
                                    {
                                        "regex": "^(?:"
                                        + "|".join(name for name in _HTTPCLIENT_METHODS if name.endswith("Async"))
                                        + ")$",
                                        "pattern": "$METHOD",
                                    },
                                ),
                            }
                        },
                        _http_argument(1, _http_url("URL")),
                    ]
                },
                {
                    "all": [
                        {
                            "has": {
                                "field": "function",
                                **_http_member(_HTTPCLIENT_RECEIVER, {"regex": "^Send(?:Async)?$"}),
                            }
                        },
                        {
                            "any": [
                                _http_argument(1, _REQUEST_MESSAGE),
                                {
                                    "all": [
                                        _http_argument(1, {"kind": "identifier", "pattern": "$REQUEST"}),
                                        _http_in_file(
                                            {
                                                "kind": "variable_declarator",
                                                "all": [
                                                    {"has": {"field": "name", "pattern": "$REQUEST"}},
                                                    {"has": _REQUEST_MESSAGE},
                                                ],
                                            }
                                        ),
                                    ]
                                },
                                _http_argument(1, {"pattern": "$URL"}),
                            ]
                        },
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
    derivation=("template_path", "verb_table", "path_join", "documented_default"),
    verb_table={**_HTTPCLIENT_METHODS, "ANY": "ANY"},
    defaults={"METHOD": "ANY"},
    doc_key="dotnet.httpclient",
    receiver="R",
    prefix=_HTTPCLIENT_PREFIX,
)


AUTH_FRAMEWORK = "auth"
ACCESS_CONTROL = "access_control"
_AUTH_TOKENS = (AUTHORIZATION, ACCESS_CONTROL)
_AUTH_ATTR_BINDING = Binding(imports=("Microsoft.AspNetCore.Authorization",))
_MINIMAL_AUTH_BINDING = Binding(implicit_types=_HOST_TYPES, path_globs=("Program.cs", "*/Program.cs"))

ASPNETCORE_AUTHORIZE = FrameworkModel(
    model_id="aspnetcore.authorize",
    framework=AUTH_FRAMEWORK,
    languages=LANGUAGES,
    binding=_AUTH_ATTR_BINDING,
    rule={
        "rule": {
            "any": [{"kind": "class_declaration"}, {"kind": "method_declaration"}],
            **_attribute("^Authorize(?:Attribute)?$"),
        }
    },
    emit=Emit(kind="augment", augment=_AUTH_TOKENS),
    doc_key="aspnetcore.authorize",
)

ASPNETCORE_ALLOW_ANONYMOUS = FrameworkModel(
    model_id="aspnetcore.allow_anonymous",
    framework=AUTH_FRAMEWORK,
    languages=LANGUAGES,
    binding=_AUTH_ATTR_BINDING,
    rule={"rule": {"kind": "method_declaration", **_attribute("^AllowAnonymous(?:Attribute)?$")}},
    emit=Emit(kind="augment", augment_remove=_AUTH_TOKENS),
    doc_key="aspnetcore.allow_anonymous",
)

_MAP_ROUTE_CALL: dict[str, Any] = {
    "kind": "invocation_expression",
    "has": {
        "field": "function",
        "kind": "member_access_expression",
        "has": {"field": "name", "regex": "^Map(?:Get|Post|Put|Delete|Patch|Methods)?$"},
    },
}
_MAP_GROUP_CALL: dict[str, Any] = {
    "kind": "invocation_expression",
    "has": {
        "field": "function",
        "kind": "member_access_expression",
        "has": {"field": "name", "regex": "^MapGroup$"},
    },
}


def _minimal_auth_rule(method: str) -> dict[str, Any]:
    """Match ``.<method>(...)`` chained on a Map* call, chained on a MapGroup declaration, or called on a group var."""
    return {
        "rule": {
            "any": [
                {
                    "kind": "invocation_expression",
                    "all": [
                        {
                            "has": {
                                "field": "function",
                                "kind": "member_access_expression",
                                "all": [
                                    {"has": {"field": "name", "regex": method}},
                                    {
                                        "has": {
                                            "field": "expression",
                                            "any": [_MAP_ROUTE_CALL, {"has": {"stopBy": "end", **_MAP_ROUTE_CALL}}],
                                        }
                                    },
                                ],
                            }
                        },
                        _IN_HOST_FILE,
                    ],
                },
                {
                    "kind": "variable_declarator",
                    "all": [
                        {"has": {"field": "name", "pattern": "$R"}},
                        {"has": {"stopBy": "end", **_MAP_GROUP_CALL}},
                        {
                            "has": {
                                "stopBy": "end",
                                "kind": "invocation_expression",
                                "has": {
                                    "field": "function",
                                    "kind": "member_access_expression",
                                    "has": {"field": "name", "regex": method},
                                },
                            }
                        },
                        _IN_HOST_FILE,
                    ],
                },
                {
                    "kind": "invocation_expression",
                    "all": [
                        {
                            "has": {
                                "field": "function",
                                "kind": "member_access_expression",
                                "all": [
                                    {"has": {"field": "expression", "kind": "identifier", "pattern": "$R"}},
                                    {"has": {"field": "name", "regex": method}},
                                ],
                            }
                        },
                        _IN_HOST_FILE,
                    ],
                },
            ]
        }
    }


ASPNETCORE_REQUIRE_AUTHORIZATION = FrameworkModel(
    model_id="aspnetcore.require_authorization",
    framework=AUTH_FRAMEWORK,
    languages=LANGUAGES,
    binding=_MINIMAL_AUTH_BINDING,
    rule=_minimal_auth_rule("^RequireAuthorization$"),
    emit=Emit(kind="augment", augment=_AUTH_TOKENS),
    doc_key="aspnetcore.require_authorization",
    receiver="R",
)

ASPNETCORE_MINIMAL_ALLOW_ANONYMOUS = FrameworkModel(
    model_id="aspnetcore.minimal_allow_anonymous",
    framework=AUTH_FRAMEWORK,
    languages=LANGUAGES,
    binding=_MINIMAL_AUTH_BINDING,
    rule=_minimal_auth_rule("^AllowAnonymous$"),
    emit=Emit(kind="augment", augment_remove=_AUTH_TOKENS),
    doc_key="aspnetcore.minimal_allow_anonymous",
    receiver="R",
)


MODELS: tuple[FrameworkModel, ...] = (
    ASPNETCORE_CONTROLLER,
    ASPNETCORE_CONVENTIONAL,
    ASPNETCORE_MINIMAL,
    ASPNET_ATTRIBUTE_ROUTING,
    ASPNET_CONVENTIONAL,
    EFCORE_DBSET,
    EFCORE_TO_TABLE,
    EFCORE_TABLE_ATTRIBUTE,
    EF6_PLURALISED_TABLE,
    DOTNET_HTTP,
    ASPNETCORE_AUTHORIZE,
    ASPNETCORE_ALLOW_ANONYMOUS,
    ASPNETCORE_REQUIRE_AUTHORIZATION,
    ASPNETCORE_MINIMAL_ALLOW_ANONYMOUS,
)

__all__ = ["DB_FRAMEWORK", "FRAMEWORK", "LANGUAGES", "MAX_COLUMNS", "MODELS"]
