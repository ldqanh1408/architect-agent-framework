"""JS/TS endpoint models (P06-67, SPEC_25 S25.63): Node ``http``, Express, NestJS, Next.js, SvelteKit, Astro.

Each model is data for the engine in ``stage1_bindings``. A file is bound by an import the code index read, or by the
documented file-route convention of its path. CodeGraph does not read a CommonJS ``require`` as an import, so a
``require`` call binds the file too, and the rule itself then asks for the literal ``require("<module>")`` (or the ESM
import) in the program: a file that requires anything else yields nothing.

Not modelled (below the S25.63 threshold): Nuxt, Deno, Fastify, Hono, Koa, Remix. ``basePath``, ``setGlobalPrefix``
and ``paths.base`` live in config files and are not read; prefixes join within one file only. MSW handlers
(``http.get(...)`` from ``msw``) are never bound: their file does not import a modelled module.

Express ``mount`` is not a model of its own: it is the same-file prefix of the Express route models
(``$APP.use($PREFIX, ..., $ROUTER)`` joins ``$PREFIX`` to the routes of ``$ROUTER``). ``app.get("title")`` with one
argument reads a setting; a route needs at least one handler.
"""

from __future__ import annotations

from typing import Any

from .stage1_models import Binding, Emit, FrameworkModel, Prefix
from .stage1_parsers_base import AUTHORIZATION, DOMAIN_ENTITY, INBOUND_PORT, OUTBOUND_CALL, PERSISTENCE

FRAMEWORK = "web_js"
LANGUAGES = frozenset({"javascript", "typescript", "tsx"})
_SOURCES = ("js", "ts")

EXPRESS_VERBS = {
    "get": "GET",
    "post": "POST",
    "put": "PUT",
    "delete": "DELETE",
    "patch": "PATCH",
    "options": "OPTIONS",
    "head": "HEAD",
    "all": "ANY",
}
NEST_VERBS = {
    "Get": "GET",
    "Post": "POST",
    "Put": "PUT",
    "Delete": "DELETE",
    "Patch": "PATCH",
    "Options": "OPTIONS",
    "Head": "HEAD",
    "All": "ANY",
}
_HTTP_EXPORTS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS")
SVELTEKIT_VERBS = {**{v: v for v in _HTTP_EXPORTS}, "fallback": "ANY"}
ASTRO_VERBS = {**{v: v for v in _HTTP_EXPORTS}, "ALL": "ANY"}
NODE_HTTP_MODULES = ("http", "https", "http2", "node:http", "node:https", "node:http2")


def _words(words: Any) -> str:
    return "^(" + "|".join(sorted(words)) + ")$"


def _module_in_program(modules: tuple[str, ...]) -> dict[str, Any]:
    """The program imports one of ``modules`` (ESM ``import`` source) or calls ``require`` with one of them."""
    source = {"kind": "string", "regex": "^[\"'](" + "|".join(m.replace(".", "\\.") for m in modules) + ")[\"']$"}
    return {
        "inside": {
            "kind": "program",
            "stopBy": "end",
            "has": {
                "stopBy": "end",
                "any": [
                    {"kind": "import_statement", "has": {"field": "source", **source}},
                    {
                        "kind": "call_expression",
                        "all": [
                            {"has": {"field": "function", "regex": "^require$"}},
                            {"has": {"field": "arguments", "has": source}},
                        ],
                    },
                ],
            },
        }
    }


def _globs(*shapes: str) -> tuple[str, ...]:
    """Each workspace-relative ``shape`` at the root or below any directory, for each JS/TS source suffix."""
    return tuple(f"{lead}{shape}.{ext}" for shape in shapes for lead in ("", "*/") for ext in _SOURCES)


# A call ``<x>.route(...)``: an Express route chain starts there.
_ROUTE_CALL = {
    "kind": "call_expression",
    "has": {"field": "function", "kind": "member_expression", "has": {"field": "property", "regex": "^route$"}},
}
_EXPRESS = ("express",)
_EXPRESS_BINDING = Binding(
    imports=_EXPRESS,
    global_functions=("require",),
    factories=("express", "express.Router", "Router"),
    types=("Router", "Express", "Application", "express.Router", "express.Express", "express.Application"),
)
# ``app.use("/api", ..., router)``: ``/api`` is the same-file prefix of the routes of ``router``. A middleware in the
# prefix position is not a path; an identifier there may be either, so it stays (a non-literal prefix is undecided).
_EXPRESS_MOUNT = Prefix(
    rules=(
        {
            "rule": {"pattern": "$APP.use($PREFIX, $$$MIDDLEWARE, $ROUTER)"},
            "constraints": {
                "PREFIX": {
                    "not": {
                        "any": [
                            {"kind": "call_expression"},
                            {"kind": "arrow_function"},
                            {"kind": "function_expression"},
                        ]
                    }
                }
            },
        },
    ),
    receiver="ROUTER",
)

NODE_HTTP_SERVER = FrameworkModel(
    model_id="node.http_server",
    framework=FRAMEWORK,
    languages=LANGUAGES,
    binding=Binding(imports=NODE_HTTP_MODULES, global_functions=("require",)),
    rule={
        "rule": {
            "all": [
                {
                    "kind": "call_expression",
                    "pattern": "$CALLEE($$$)",
                    "has": {"field": "function", "regex": "^(?:(?:http|https|http2)\\.)?createServer$"},
                },
                _module_in_program(NODE_HTTP_MODULES),
            ]
        }
    },
    emit=Emit(kind="listener", name="{CALLEE}", tokens=(INBOUND_PORT,), declaration="CALLEE"),
    doc_key="node.http_server",
)

EXPRESS_ROUTE = FrameworkModel(
    model_id="express.route",
    framework=FRAMEWORK,
    languages=LANGUAGES,
    binding=_EXPRESS_BINDING,
    # ``$PATH, $$$`` needs a second argument: at least one handler.
    rule={
        "rule": {"all": [{"pattern": "$R.$VERB($PATH, $$$)"}, _module_in_program(_EXPRESS)]},
        "constraints": {
            "VERB": {"regex": _words(EXPRESS_VERBS)},
            "R": {"not": {"any": [_ROUTE_CALL, {"has": {"stopBy": "end", **_ROUTE_CALL}}]}},
        },
    },
    emit=Emit(kind="endpoint", name="{verb} {path}", tokens=(INBOUND_PORT,), path="PATH", verb_capture="VERB"),
    derivation=("verb_table", "path_join"),
    doc_key="express.route",
    required=("PATH",),
    receiver="R",
    prefix=_EXPRESS_MOUNT,
    verb_table=EXPRESS_VERBS,
)

EXPRESS_ROUTE_CHAIN = FrameworkModel(
    model_id="express.route_chain",
    framework=FRAMEWORK,
    languages=LANGUAGES,
    binding=_EXPRESS_BINDING,
    # One match per verb of ``$R.route($PATH).get(h).post(h)``: the verb name, inside a call with a handler, whose
    # object chain holds the ``route`` call.
    rule={
        "rule": {
            "all": [
                {"kind": "property_identifier", "pattern": "$VERB"},
                {
                    "inside": {
                        "kind": "member_expression",
                        "has": {"field": "object", "stopBy": "end", "pattern": "$R.route($PATH)"},
                        "inside": {
                            "kind": "call_expression",
                            "any": [{"pattern": "$C.$VERB($H)"}, {"pattern": "$C.$VERB($H, $$$)"}],
                        },
                    }
                },
                _module_in_program(_EXPRESS),
            ]
        },
        "constraints": {"VERB": {"regex": _words(EXPRESS_VERBS)}},
    },
    emit=Emit(kind="endpoint", name="{verb} {path}", tokens=(INBOUND_PORT,), path="PATH", verb_capture="VERB"),
    derivation=("verb_table", "path_join"),
    doc_key="express.route_chain",
    required=("PATH",),
    receiver="R",
    prefix=_EXPRESS_MOUNT,
    verb_table=EXPRESS_VERBS,
)

# A Nest verb decorator ``@Get()``, ``@Get(":id")``, or an import alias of one (``import { Get as G }``: ``@G()``).
_NEST_DECORATOR = {
    "all": [
        {"kind": "decorator"},
        {"any": [{"pattern": "@$D()"}, {"pattern": "@$D($PATH)"}, {"pattern": "@$D($PATH, $$$)"}]},
        {
            "any": [
                {
                    "inside": {
                        "kind": "program",
                        "stopBy": "end",
                        "has": {
                            "kind": "import_specifier",
                            "stopBy": "end",
                            "all": [
                                {"has": {"field": "alias", "pattern": "$D"}},
                                {"has": {"field": "name", "pattern": "$V", "regex": _words(NEST_VERBS)}},
                            ],
                        },
                    }
                },
                {"has": {"kind": "call_expression", "has": {"field": "function", "pattern": "$V", "regex": _words(NEST_VERBS)}}},
            ]
        },
    ]
}

NESTJS_CONTROLLER = FrameworkModel(
    model_id="nestjs.controller",
    framework=FRAMEWORK,
    languages=LANGUAGES,
    binding=Binding(imports=("@nestjs/common",)),
    # The method whose decorators (the run of decorator siblings before it) hold a verb decorator.
    rule={
        "rule": {
            "kind": "method_definition",
            "follows": {"stopBy": {"not": {"kind": "decorator"}}, **_NEST_DECORATOR},
        }
    },
    emit=Emit(kind="endpoint", name="{verb} {path}", tokens=(INBOUND_PORT,), path="PATH", verb_capture="V"),
    derivation=("verb_table", "path_join", "documented_default"),
    doc_key="nestjs.controller",
    required=("PATH",),
    prefix=Prefix(
        rules=(
            {"rule": {"kind": "class_declaration", "has": {"kind": "decorator", "pattern": "@Controller($PREFIX)"}}},
            {"rule": {"kind": "export_statement", "has": {"kind": "decorator", "pattern": "@Controller($PREFIX)"}}},
        ),
    ),
    verb_table=NEST_VERBS,
    defaults={"PATH": ""},
)


def _exported(words: Any) -> dict[str, Any]:
    """An exported function or ``const`` named one of ``words`` (captured as ``$V``)."""
    name = {"field": "name", "pattern": "$V", "regex": _words(words)}
    return {
        "rule": {
            "any": [
                {"kind": "function_declaration", "has": name, "inside": {"kind": "export_statement"}},
                {
                    "kind": "variable_declarator",
                    "has": name,
                    "inside": {"kind": "lexical_declaration", "inside": {"kind": "export_statement"}},
                },
            ]
        }
    }


NEXTJS_APP_ROUTE = FrameworkModel(
    model_id="nextjs.app_route",
    framework=FRAMEWORK,
    languages=LANGUAGES,
    binding=Binding(path_globs=_globs("app/route", "app/*/route")),
    rule=_exported(_HTTP_EXPORTS),
    emit=Emit(kind="endpoint", name="{verb} {path}", tokens=(INBOUND_PORT,), verb_capture="V", declaration="V"),
    derivation=("file_route",),
    doc_key="nextjs.app_route",
    file_root="next/app",
)

NEXTJS_PAGES_API = FrameworkModel(
    model_id="nextjs.pages_api",
    framework=FRAMEWORK,
    languages=LANGUAGES,
    binding=Binding(path_globs=_globs("pages/api/*")),
    rule={"rule": {"kind": "export_statement", "regex": "^export\\s+default\\b"}},
    emit=Emit(kind="endpoint", name="{verb} {path}", tokens=(INBOUND_PORT,), verb_capture="VERB"),
    derivation=("file_route", "documented_default"),
    doc_key="nextjs.pages_api",
    file_root="next/pages",
    defaults={"VERB": "ANY"},  # an API route answers every method
)

SVELTEKIT_SERVER = FrameworkModel(
    model_id="sveltekit.server",
    framework=FRAMEWORK,
    languages=LANGUAGES,
    binding=Binding(path_globs=_globs("src/routes/+server", "src/routes/*/+server")),
    rule=_exported(SVELTEKIT_VERBS),
    emit=Emit(kind="endpoint", name="{verb} {path}", tokens=(INBOUND_PORT,), verb_capture="V", declaration="V"),
    derivation=("file_route", "verb_table"),
    doc_key="sveltekit.server",
    file_root="sveltekit/routes",
    verb_table=SVELTEKIT_VERBS,
)

ASTRO_ENDPOINT = FrameworkModel(
    model_id="astro.endpoint",
    framework=FRAMEWORK,
    languages=LANGUAGES,
    binding=Binding(path_globs=_globs("src/pages/*")),
    rule=_exported(ASTRO_VERBS),
    emit=Emit(kind="endpoint", name="{verb} {path}", tokens=(INBOUND_PORT,), verb_capture="V", declaration="V"),
    derivation=("file_route", "verb_table"),
    doc_key="astro.endpoint",
    file_root="astro/pages",
    verb_table=ASTRO_VERBS,
)

_ORM_SLOTS = tuple(f"C{n}" for n in range(1, 33))
_ORM_LITERAL = {"kind": "string"}
_ORM_EMITS = {
    "table": ("table", "TABLE", (PERSISTENCE, DOMAIN_ENTITY), ("TABLE",)),
    "verbatim": ("table", "NAME", (PERSISTENCE, DOMAIN_ENTITY), ()),
    "entity": ("entity", "NAME", (DOMAIN_ENTITY,), ()),
    "default": ("table", "NAME", (PERSISTENCE,), ("TABLE",)),
}


def _orm_model(model_id: str, module: str, doc_key: str, emit: str, rule: dict[str, Any]) -> FrameworkModel:
    kind, name, tokens, required = _ORM_EMITS[emit]
    return FrameworkModel(
        model_id=model_id,
        framework="db_js",
        languages=LANGUAGES,
        binding=Binding(imports=(module,), global_functions=("require",)),
        rule={"rule": {"all": [_module_in_program((module,)), rule]}},
        emit=Emit(kind=kind, name="{" + name + "}", tokens=tokens, members=_ORM_SLOTS, declaration="NAME"),
        doc_key=doc_key,
        required=required,
    )


def _orm_arg(position: int, rule: dict[str, Any]) -> dict[str, Any]:
    argument = {"all": [{"nthChild": position}, rule]} if position else rule
    return {"has": {"field": "arguments", "has": argument}}


def _orm_value(key: str, value: dict[str, Any]) -> dict[str, Any]:
    return {
        "kind": "object",
        "has": {
            "kind": "pair",
            "all": [
                {"has": {"field": "key", "regex": f"^(?:{key}|['\"]{key}['\"])$"}},
                {"has": {"field": "value", **value}},
            ],
        },
    }


def _orm_optional(rule: dict[str, Any], kind: str) -> dict[str, Any]:
    return {"any": [rule, {"kind": kind}]}


def _orm_func(name: str, *rules: dict[str, Any]) -> dict[str, Any]:
    return {"kind": "call_expression", "all": [{"has": {"field": "function", "regex": name}}, *rules]}


def _typeorm_decorator(names: tuple[str, ...], *rules: dict[str, Any]) -> dict[str, Any]:
    pattern = r"^(?:\w+\.)?(?:" + "|".join(names) + ")$"
    return {"has": {"kind": "decorator", "has": _orm_func(pattern, *rules)}}


_TYPEORM_ENTITY = ("Entity",)
_TYPEORM_COLUMN_NAMES = (
    "Column",
    "PrimaryColumn",
    "PrimaryGeneratedColumn",
    "CreateDateColumn",
    "UpdateDateColumn",
    "DeleteDateColumn",
    "VersionColumn",
)
_TYPEORM_COLUMN = {
    "all": [
        {"not": {"kind": "method_definition"}},
        _typeorm_decorator(_TYPEORM_COLUMN_NAMES),
    ]
}


def _typeorm_column(position: int, capture: str) -> dict[str, Any]:
    explicit = _typeorm_decorator(_TYPEORM_COLUMN_NAMES, _orm_arg(0, _orm_value("name", {"regex": "."})))
    name = {
        "any": [
            _typeorm_decorator(
                _TYPEORM_COLUMN_NAMES, _orm_arg(0, _orm_value("name", {**_ORM_LITERAL, "pattern": f"${capture}"}))
            ),
            {
                "all": [
                    {"not": explicit},
                    {
                        "any": [
                            {"has": {"field": "name", "pattern": f"${capture}"}},
                            {"has": {"field": "property", "pattern": f"${capture}"}},
                        ]
                    },
                ]
            },
        ]
    }
    return _orm_optional(
        {
            "has": {
                "kind": "class_body",
                "has": {
                    "all": [
                        _TYPEORM_COLUMN,
                        {"nthChild": {"position": position, "ofRule": _TYPEORM_COLUMN}},
                        name,
                    ]
                },
            }
        },
        "class_declaration",
    )


_TYPEORM_CLASS = {
    "kind": "class_declaration",
    "all": [
        {"has": {"field": "name", "pattern": "$NAME"}},
        *(_typeorm_column(n, c) for n, c in enumerate(_ORM_SLOTS, 1)),
    ],
}
_TYPEORM_OVERRIDE = _typeorm_decorator(
    _TYPEORM_ENTITY,
    _orm_arg(
        1,
        {
            "any": [
                _orm_value("name", {"pattern": "$TABLE"}),
                {"not": {"kind": "object"}, "pattern": "$TABLE"},
            ]
        },
    ),
)


def _typeorm(model_id: str, mode: str) -> FrameworkModel:
    annotation = (
        _TYPEORM_OVERRIDE
        if mode == "table"
        else {
            "all": [_typeorm_decorator(_TYPEORM_ENTITY), {"not": _TYPEORM_OVERRIDE}],
        }
    )
    return _orm_model(
        model_id,
        "typeorm",
        "typeorm.entity",
        mode,
        {
            "any": [
                {"all": [_TYPEORM_CLASS, annotation]},
                {"kind": "export_statement", "all": [{"has": _TYPEORM_CLASS}, annotation]},
            ]
        },
    )


def _orm_program_contains(rule: dict[str, Any]) -> dict[str, Any]:
    return {"inside": {"kind": "program", "stopBy": "end", "has": {"stopBy": "end", **rule}}}


def _orm_receiver(method: str, capture: str) -> dict[str, Any]:
    return {
        "has": {
            "field": "function",
            "kind": "member_expression",
            "all": [
                {"has": {"field": "property", "regex": f"^{method}$"}},
                {"has": {"field": "object", "pattern": f"${capture}"}},
            ],
        }
    }


def _orm_constructor(regex: str, *rules: dict[str, Any]) -> dict[str, Any]:
    return {"kind": "new_expression", "all": [{"has": {"field": "constructor", "regex": regex}}, *rules]}


def _orm_variable(capture: str, value: dict[str, Any]) -> dict[str, Any]:
    return {
        "kind": "variable_declarator",
        "all": [
            {"has": {"field": "name", "pattern": f"${capture}"}},
            {"has": {"field": "value", **value}},
        ],
    }


def _orm_object_column(position: int, capture: str, override: str = "") -> dict[str, Any]:
    pair = {
        "kind": "pair",
        "has": {
            "field": "key",
            "any": [
                {"kind": "property_identifier"},
                {"kind": "string"},
                {"kind": "number"},
            ],
        },
    }
    spelling = {"has": {"field": "key", "pattern": f"${capture}"}}
    if override:
        declared = {"has": {"field": "value", **_orm_value(override, {"regex": "."})}}
        spelling = {
            "any": [
                {"has": {"field": "value", **_orm_value(override, {**_ORM_LITERAL, "pattern": f"${capture}"})}},
                {"all": [{"not": declared}, spelling]},
            ]
        }
    return {
        "kind": "object",
        "has": {
            "all": [
                pair,
                {"nthChild": {"position": position, "ofRule": pair}},
                spelling,
            ]
        },
    }


_SEQUELIZE_INSTANCE = _orm_program_contains(
    _orm_variable(
        "SEQUELIZE",
        _orm_constructor(r"^(?:\w+\.)?(?:Sequelize|sequelize)$"),
    )
)
_SEQUELIZE_CLASS = _orm_program_contains(
    {
        "kind": "class_declaration",
        "all": [
            {"has": {"field": "name", "pattern": "$INIT_CLASS"}},
            {"has": {"kind": "class_heritage", "regex": r"^extends\s+(?:\w+\.)?Model(?:[<\s]|$)"}},
        ],
    }
)


def _sequelize_columns(attributes: int, options: int) -> dict[str, Any]:
    return _orm_optional(
        {
            "all": [
                {"not": _orm_arg(options, _orm_value("underscored", {"kind": "true"}))},
                *(
                    _orm_optional(_orm_arg(attributes, _orm_object_column(n, c, "field")), "call_expression")
                    for n, c in enumerate(_ORM_SLOTS, 1)
                ),
            ]
        },
        "call_expression",
    )


def _sequelize_rule(mode: str, init: bool) -> dict[str, Any]:
    attributes, options = (1, 2) if init else (2, 3)
    declared = _orm_arg(options, _orm_value("tableName", {"pattern": "$TABLE"}))
    freeze = _orm_arg(options, _orm_value("freezeTableName", {"kind": "true"}))
    if mode == "table":
        table = declared
    else:
        table = {"all": [{"not": declared}, freeze if mode == "verbatim" else {"not": freeze}]}
    if init:
        receiver = {
            "all": [
                _orm_receiver("init", "INIT_CLASS"),
                _SEQUELIZE_CLASS,
                {
                    "any": [
                        _orm_arg(options, _orm_value("modelName", {**_ORM_LITERAL, "pattern": "$NAME"})),
                        {
                            "all": [
                                {"not": _orm_arg(options, _orm_value("modelName", {"regex": "."}))},
                                _orm_receiver("init", "NAME"),
                            ]
                        },
                    ]
                },
            ]
        }
    else:
        receiver = {
            "all": [
                _orm_receiver("define", "SEQUELIZE"),
                _SEQUELIZE_INSTANCE,
                _orm_arg(1, {**_ORM_LITERAL, "pattern": "$NAME"}),
            ]
        }
    return {"kind": "call_expression", "all": [receiver, table, _sequelize_columns(attributes, options)]}


def _sequelize(model_id: str, mode: str) -> FrameworkModel:
    return _orm_model(
        model_id,
        "sequelize",
        "sequelize.model",
        mode,
        {
            "any": [
                _sequelize_rule(mode, False),
                _sequelize_rule(mode, True),
            ]
        },
    )


def _mongoose_schema(*rules: dict[str, Any]) -> dict[str, Any]:
    constructor = _orm_constructor(r"^(?:\w+\.)?Schema$", *rules)
    return {
        "any": [
            _orm_arg(2, constructor),
            {
                "all": [
                    _orm_arg(2, {"kind": "identifier", "pattern": "$SCHEMA"}),
                    _orm_program_contains(_orm_variable("SCHEMA", constructor)),
                ]
            },
        ]
    }


_MONGOOSE_COLLECTION = {
    "any": [
        _orm_arg(3, {"pattern": "$TABLE"}),
        _mongoose_schema(_orm_arg(2, _orm_value("collection", {"pattern": "$TABLE"}))),
    ]
}


def _mongoose(model_id: str, mode: str) -> FrameworkModel:
    return _orm_model(
        model_id,
        "mongoose",
        "mongoose.collection",
        mode,
        _orm_func(
            r"^(?:\w+\.)?model$",
            _orm_arg(1, {**_ORM_LITERAL, "pattern": "$NAME"}),
            _orm_arg(2, {"regex": "."}),
            _MONGOOSE_COLLECTION if mode == "table" else {"not": _MONGOOSE_COLLECTION},
            *(
                _orm_optional(_mongoose_schema(_orm_arg(1, _orm_object_column(n, c))), "call_expression")
                for n, c in enumerate(_ORM_SLOTS, 1)
            ),
        ),
    )


_HTTP_JS_VERBS = {
    key: verb
    for verb in ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "CONNECT", "TRACE")
    for key in (verb, verb.lower())
}
_HTTP_JS_VERBS["getJSON"] = "GET"
_METHOD_PROPERTY = {**{k: v for k, v in _HTTP_JS_VERBS.items() if k.islower()}, "getJSON": "GET"}


def _js_method(receiver: dict[str, Any], names: str, capture: bool = False) -> dict[str, Any]:
    method: dict[str, Any] = {"field": "property", "regex": names}
    if capture:
        method["pattern"] = "$METHOD"
    return {
        "has": {
            "field": "function",
            "kind": "member_expression",
            "all": [
                {"has": {"field": "object", **receiver}},
                {"has": method},
            ],
        }
    }


def _js_methods(receiver: dict[str, Any], verbs: tuple[str, ...] = tuple(_METHOD_PROPERTY)) -> dict[str, Any]:
    return {"all": [_js_method(receiver, _words(verbs), True), _orm_arg(1, {"pattern": "$URL"})]}


def _js_method_option(position: int, *keys: str) -> dict[str, Any]:
    return _orm_optional(
        {"any": [_orm_arg(position, _orm_value(key, {"pattern": "$METHOD"})) for key in keys]}, "call_expression"
    )


def _js_http_client(
    model_id: str,
    rule: dict[str, Any],
    *,
    binding: Binding,
    server: bool = False,
    prefix: Prefix | None = None,
    languages: frozenset[str] = LANGUAGES,
) -> FrameworkModel:
    return FrameworkModel(
        model_id=model_id,
        framework="client",
        languages=languages,
        binding=binding,
        rule={"rule": {"kind": "call_expression", **rule}},
        emit=Emit(
            kind="call",
            name="{verb} {path}",
            verb_capture="METHOD",
            path="URL",
            url=True,
            absolute_tokens=(OUTBOUND_CALL,),
            relative_tokens=(OUTBOUND_CALL if server else "backend_call",),
        ),
        derivation=("template_path", "documented_default", "verb_table") + (("path_join",) if prefix else ()),
        defaults={"METHOD": "GET"},
        verb_table=_HTTP_JS_VERBS,
        doc_key=model_id,
        required=("URL",),
        prefix=prefix,
        receiver="R" if prefix else "",
    )


FETCH_HTTP = _js_http_client(
    "fetch.call",
    {
        "all": [
            {"has": {"field": "function", "regex": r"^(?:(?:window|globalThis)\.)?fetch$"}},
            _orm_arg(1, {"pattern": "$URL"}),
            _js_method_option(2, "method"),
            {
                "not": _orm_program_contains(
                    {
                        "any": [
                            {"kind": "variable_declarator", "has": {"field": "name", "regex": "^fetch$"}},
                            {"kind": "function_declaration", "has": {"field": "name", "regex": "^fetch$"}},
                        ]
                    }
                )
            },
        ]
    },
    binding=Binding(path_globs=("*",)),
)

_AXIOS_FACTORY = _orm_func(r"^axios\.create$")
_AXIOS_RECEIVER = {
    "any": [
        {"regex": "^axios$", "pattern": "$R"},
        {
            "all": [
                {"kind": "identifier", "pattern": "$R"},
                _orm_program_contains(_orm_variable("R", _AXIOS_FACTORY)),
            ]
        },
    ]
}
_AXIOS_BASE = Prefix(
    rules=(
        {
            "rule": _orm_variable(
                "R",
                _orm_func(
                    r"^axios\.create$",
                    _orm_arg(1, _orm_value("baseURL", {"pattern": "$PREFIX"})),
                ),
            )
        },
    ),
    receiver="R",
)

AXIOS_HTTP = _js_http_client(
    "axios.call",
    {
        "all": [
            _module_in_program(("axios",)),
            {
                "any": [
                    _js_methods(_AXIOS_RECEIVER),
                    {
                        "all": [
                            {
                                "any": [
                                    _js_method(_AXIOS_RECEIVER, "^request$"),
                                    {"has": {"field": "function", **_AXIOS_RECEIVER}},
                                ]
                            },
                            {
                                "any": [
                                    {
                                        "all": [
                                            _orm_arg(1, _orm_value("url", {"pattern": "$URL"})),
                                            _js_method_option(1, "method"),
                                        ]
                                    },
                                    {
                                        "all": [
                                            _orm_arg(1, {"not": {"kind": "object"}, "pattern": "$URL"}),
                                            _js_method_option(2, "method"),
                                        ]
                                    },
                                ]
                            },
                        ]
                    },
                ]
            },
        ]
    },
    binding=Binding(imports=("axios",), global_functions=("require",)),
    prefix=_AXIOS_BASE,
)

_ANGULAR_CLIENT_DECLARATION = {
    "any": [
        {"kind": "required_parameter"},
        {"kind": "optional_parameter"},
        {"kind": "public_field_definition"},
    ],
    "all": [
        {
            "any": [
                {"has": {"field": "pattern", "pattern": "$HTTP"}},
                {"has": {"field": "name", "pattern": "$HTTP"}},
            ]
        },
        {
            "any": [
                {"has": {"field": "type", "regex": r"^:\s*HttpClient$"}},
                {"has": {"field": "value", **_orm_func("^inject$", _orm_arg(1, {"regex": "^HttpClient$"}))}},
            ]
        },
    ],
}
_ANGULAR_RECEIVER = {
    "kind": "member_expression",
    "all": [
        {"has": {"field": "object", "kind": "this"}},
        {"has": {"field": "property", "pattern": "$HTTP"}},
        {
            "inside": {
                "stopBy": "end",
                "kind": "class_declaration",
                "has": {
                    "stopBy": "end",
                    **_ANGULAR_CLIENT_DECLARATION,
                },
            }
        },
    ],
}
ANGULAR_HTTP = _js_http_client(
    "angular.httpclient",
    {
        "any": [
            _js_methods(_ANGULAR_RECEIVER),
            {
                "all": [
                    _js_method(_ANGULAR_RECEIVER, "^request$"),
                    _orm_arg(1, {"pattern": "$METHOD"}),
                    _orm_arg(2, {"pattern": "$URL"}),
                ]
            },
        ]
    },
    binding=Binding(imports=("@angular/common/http",)),
    languages=frozenset({"typescript", "tsx"}),
)

_JQUERY_RECEIVER = {"regex": r"^(?:\$|jQuery|jquery)$"}
JQUERY_HTTP = _js_http_client(
    "jquery.ajax",
    {
        "all": [
            {"any": [_module_in_program(("jquery",)), {"has": {"field": "function", "regex": r"^jQuery\."}}]},
            {
                "any": [
                    _js_methods(_JQUERY_RECEIVER, ("get", "post", "getJSON")),
                    {
                        "all": [
                            _js_method(_JQUERY_RECEIVER, "^ajax$"),
                            {
                                "any": [
                                    {
                                        "all": [
                                            _orm_arg(1, _orm_value("url", {"pattern": "$URL"})),
                                            _js_method_option(1, "method", "type"),
                                        ]
                                    },
                                    {
                                        "all": [
                                            _orm_arg(1, {"not": {"kind": "object"}, "pattern": "$URL"}),
                                            _js_method_option(2, "method", "type"),
                                        ]
                                    },
                                ]
                            },
                        ]
                    },
                ]
            },
        ]
    },
    binding=Binding(imports=("jquery",), global_functions=("require", "jQuery", "$.ajax", "jQuery.ajax")),
)

ANGULARJS_HTTP = _js_http_client(
    "angularjs.http",
    {
        "all": [
            _orm_program_contains(
                {
                    "any": [
                        {"kind": "formal_parameters", "has": {"stopBy": "end", "regex": r"^\$http$"}},
                        {"kind": "string", "regex": r"""^['"]\$http['"]$"""},
                    ]
                }
            ),
            {
                "any": [
                    _js_methods({"regex": r"^\$http$"}),
                    _orm_func(
                        r"^\$http$", _orm_arg(1, _orm_value("url", {"pattern": "$URL"})), _js_method_option(1, "method")
                    ),
                ]
            },
        ]
    },
    binding=Binding(path_globs=("*",)),
)

_NODE_HTTP_RECEIVER = {"regex": "^(?:http|https|http2)$"}
NODE_HTTP_CLIENT = _js_http_client(
    "node.http_request",
    {
        "all": [
            _module_in_program(NODE_HTTP_MODULES),
            {
                "any": [
                    _js_methods(_NODE_HTTP_RECEIVER, ("get",)),
                    {
                        "all": [
                            _js_method(_NODE_HTTP_RECEIVER, "^request$"),
                            _orm_arg(1, {"pattern": "$URL"}),
                            _js_method_option(2, "method"),
                        ]
                    },
                ]
            },
        ]
    },
    binding=Binding(imports=NODE_HTTP_MODULES, global_functions=("require",)),
    server=True,
)

# Client-side view, file-route and state models (P06-73, SPEC_25 S25.69).
VIEWS_FRAMEWORK = "views"
USER_FACING_VIEW = "user_facing_view"
CLIENT_STATE = "client_state"
_PAGE_SOURCES = ("js", "jsx", "ts", "tsx")


def _page_globs(*shapes: str) -> tuple[str, ...]:
    return tuple(f"{lead}{shape}.{ext}" for shape in shapes for lead in ("", "*/") for ext in _PAGE_SOURCES)


def _pair_key(key: str) -> dict[str, Any]:
    return {"kind": "pair", "has": {"field": "key", "regex": f"^(?:{key}|['\"]{key}['\"])$"}}


def _pair_value(key: str, value: dict[str, Any]) -> dict[str, Any]:
    return {
        "kind": "pair",
        "all": [
            {"has": {"field": "key", "regex": f"^(?:{key}|['\"]{key}['\"])$"}},
            {"has": {"field": "value", **value}},
        ],
    }


_RR_MODULES = ("react-router", "react-router-dom")
_RR_CALL = {
    "kind": "call_expression",
    "has": {
        "field": "function",
        "regex": r"^(?:\w+\.)?(?:createBrowserRouter|createHashRouter|createMemoryRouter|useRoutes)$",
    },
}
_RR_OBJECT_CONTAINER: dict[str, Any] = {
    "any": [
        {"inside": {"kind": "array", "inside": {"kind": "arguments", "inside": _RR_CALL}}},
        {
            "all": [
                {"inside": {"kind": "array", "inside": _pair_key("children")}},
                {"inside": {"stopBy": "end", **_RR_CALL}},
            ]
        },
    ]
}

REACT_ROUTER_OBJECTS = FrameworkModel(
    model_id="react_router.objects",
    framework=VIEWS_FRAMEWORK,
    languages=LANGUAGES,
    binding=Binding(imports=_RR_MODULES, global_functions=("require",)),
    rule={
        "rule": {
            "kind": "object",
            "all": [
                _module_in_program(_RR_MODULES),
                _RR_OBJECT_CONTAINER,
                {
                    "any": [
                        {"has": _pair_value("path", {"pattern": "$PATH"})},
                        {"all": [{"has": _pair_value("index", {"kind": "true"})}, {"not": {"has": _pair_key("path")}}]},
                    ]
                },
            ],
        }
    },
    emit=Emit(kind="view", name="{path}", tokens=(USER_FACING_VIEW,), path="PATH"),
    derivation=("verbatim", "path_join", "documented_default"),
    doc_key="react_router.objects",
    required=("PATH",),
    defaults={"PATH": ""},
    prefix=Prefix(
        rules=(
            {
                "rule": {
                    "kind": "object",
                    "all": [
                        _RR_OBJECT_CONTAINER,
                        {"has": _pair_value("path", {"pattern": "$PREFIX"})},
                        {"has": _pair_key("children")},
                    ],
                }
            },
        ),
        reset_markers=("/",),
    ),
)

_JSX_ROUTE_NAME = {"field": "name", "regex": r"^(?:\w+\.)?Route$"}
_JSX_PATH_ATTR = {
    "kind": "jsx_attribute",
    "all": [
        {"has": {"kind": "property_identifier", "regex": "^path$"}},
        {"has": {"any": [{"kind": "string", "pattern": "$PATH"}, {"kind": "jsx_expression", "pattern": "$PATH"}]}},
    ],
}
_JSX_PREFIX_ATTR = {
    "kind": "jsx_attribute",
    "all": [
        {"has": {"kind": "property_identifier", "regex": "^path$"}},
        {"has": {"any": [{"kind": "string", "pattern": "$PREFIX"}, {"kind": "jsx_expression", "pattern": "$PREFIX"}]}},
    ],
}
_JSX_HAS_PATH = {"kind": "jsx_attribute", "has": {"kind": "property_identifier", "regex": "^path$"}}
_JSX_INDEX_ATTR = {
    "kind": "jsx_attribute",
    "all": [
        {"has": {"kind": "property_identifier", "regex": "^index$"}},
        {"not": {"has": {"kind": "jsx_expression", "has": {"kind": "false"}}}},
    ],
}
_JSX_PATH_OR_INDEX = {
    "any": [
        {"has": _JSX_PATH_ATTR},
        {"all": [{"has": _JSX_INDEX_ATTR}, {"not": {"has": _JSX_HAS_PATH}}]},
    ]
}

REACT_ROUTER_JSX = FrameworkModel(
    model_id="react_router.jsx",
    framework=VIEWS_FRAMEWORK,
    languages=frozenset({"javascript", "tsx"}),
    binding=Binding(imports=_RR_MODULES, global_functions=("require",)),
    rule={
        "rule": {
            "all": [
                _module_in_program(_RR_MODULES),
                {
                    "any": [
                        {"kind": "jsx_self_closing_element", "all": [{"has": _JSX_ROUTE_NAME}, _JSX_PATH_OR_INDEX]},
                        {
                            "kind": "jsx_element",
                            "has": {
                                "field": "open_tag",
                                "kind": "jsx_opening_element",
                                "all": [{"has": _JSX_ROUTE_NAME}, _JSX_PATH_OR_INDEX],
                            },
                        },
                    ]
                },
            ]
        }
    },
    emit=Emit(kind="view", name="{path}", tokens=(USER_FACING_VIEW,), path="PATH"),
    derivation=("verbatim", "path_join", "documented_default"),
    doc_key="react_router.jsx",
    required=("PATH",),
    defaults={"PATH": ""},
    prefix=Prefix(
        rules=(
            {
                "rule": {
                    "kind": "jsx_element",
                    "has": {
                        "field": "open_tag",
                        "kind": "jsx_opening_element",
                        "all": [{"has": _JSX_ROUTE_NAME}, {"has": _JSX_PREFIX_ATTR}],
                    },
                }
            },
        ),
        reset_markers=("/",),
    ),
)

_RR_DEV_MODULES = ("@react-router/dev/routes",)
REACT_ROUTER_FRAMEWORK = FrameworkModel(
    model_id="react_router.framework",
    framework=VIEWS_FRAMEWORK,
    languages=LANGUAGES,
    binding=Binding(imports=_RR_DEV_MODULES, global_functions=("require",)),
    rule={
        "rule": {
            "all": [
                _module_in_program(_RR_DEV_MODULES),
                {
                    "any": [
                        _orm_func(r"^(?:\w+\.)?route$", _orm_arg(1, {"pattern": "$PATH"})),
                        _orm_func(r"^(?:\w+\.)?index$"),
                    ]
                },
            ]
        }
    },
    emit=Emit(kind="view", name="{path}", tokens=(USER_FACING_VIEW,), path="PATH"),
    derivation=("verbatim", "path_join", "documented_default"),
    doc_key="react_router.framework",
    required=("PATH",),
    defaults={"PATH": ""},
    prefix=Prefix(
        rules=(
            {"rule": _orm_func(r"^(?:\w+\.)?prefix$", _orm_arg(1, {"pattern": "$PREFIX"}))},
            {"rule": _orm_func(r"^(?:\w+\.)?route$", _orm_arg(1, {"pattern": "$PREFIX"}), _orm_arg(3, {"kind": "array"}))},
        ),
        reset_markers=("/",),
    ),
)

_VUE_ROUTER_MODULES = ("vue-router",)
_VUE_CREATE_ROUTER = _orm_func(r"^(?:\w+\.)?createRouter$")
_VUE_TYPED_ROUTES = {
    "kind": "variable_declarator",
    "regex": r"^[\w$]+\s*:\s*[^=]*\bRouteRecordRaw\b",
}
_VUE_ROUTE_CONTAINER: dict[str, Any] = {
    "any": [
        {
            "inside": {
                "kind": "array",
                "inside": {
                    "kind": "pair",
                    "all": [
                        {"has": {"field": "key", "regex": "^routes$"}},
                        {"inside": {"kind": "object", "inside": {"kind": "arguments", "inside": _VUE_CREATE_ROUTER}}},
                    ],
                },
            }
        },
        {"inside": {"kind": "array", "inside": _VUE_TYPED_ROUTES}},
        {
            "all": [
                {"inside": {"kind": "array", "inside": _pair_key("children")}},
                {"inside": {"stopBy": "end", "any": [_VUE_CREATE_ROUTER, _VUE_TYPED_ROUTES]}},
            ]
        },
    ]
}

VUE_ROUTER_ROUTES = FrameworkModel(
    model_id="vue_router.routes",
    framework=VIEWS_FRAMEWORK,
    languages=LANGUAGES,
    binding=Binding(imports=_VUE_ROUTER_MODULES, global_functions=("require",)),
    rule={
        "rule": {
            "kind": "object",
            "all": [
                _module_in_program(_VUE_ROUTER_MODULES),
                _VUE_ROUTE_CONTAINER,
                {"has": _pair_value("path", {"pattern": "$PATH"})},
                {
                    "not": {
                        "all": [
                            {"has": _pair_key("redirect")},
                            {
                                "not": {
                                    "any": [
                                        {"has": _pair_key("component")},
                                        {"has": _pair_key("components")},
                                        {"has": _pair_key("children")},
                                    ]
                                }
                            },
                        ]
                    }
                },
            ],
        }
    },
    emit=Emit(kind="view", name="{path}", tokens=(USER_FACING_VIEW,), path="PATH"),
    derivation=("verbatim", "path_join"),
    doc_key="vue_router.routes",
    required=("PATH",),
    prefix=Prefix(
        rules=(
            {
                "rule": {
                    "kind": "object",
                    "all": [
                        _VUE_ROUTE_CONTAINER,
                        {"has": _pair_value("path", {"pattern": "$PREFIX"})},
                        {"has": _pair_key("children")},
                    ],
                }
            },
        ),
        reset_markers=("/",),
    ),
)

_ANGULAR_ROUTER_MODULES = ("@angular/router",)
_NG_TYPED_ROUTES = {
    "kind": "variable_declarator",
    "has": {"field": "type", "regex": r"^:\s*(?:readonly\s+)?Routes\b"},
}
_NG_ROUTER_CALL = {
    "kind": "call_expression",
    "has": {"field": "function", "regex": r"^(?:RouterModule\.(?:forRoot|forChild)|provideRouter)$"},
}
_NG_ROUTE_CONTAINER: dict[str, Any] = {
    "any": [
        {"inside": {"kind": "array", "inside": _NG_TYPED_ROUTES}},
        {"inside": {"kind": "array", "inside": {"kind": "arguments", "inside": _NG_ROUTER_CALL}}},
        {
            "all": [
                {"inside": {"kind": "array", "inside": _pair_key("children")}},
                {"inside": {"stopBy": "end", "any": [_NG_TYPED_ROUTES, _NG_ROUTER_CALL]}},
            ]
        },
    ]
}

ANGULAR_ROUTES = FrameworkModel(
    model_id="angular.routes",
    framework=VIEWS_FRAMEWORK,
    languages=frozenset({"typescript", "tsx"}),
    binding=Binding(imports=_ANGULAR_ROUTER_MODULES, global_functions=("require",)),
    rule={
        "rule": {
            "kind": "object",
            "all": [
                _module_in_program(_ANGULAR_ROUTER_MODULES),
                _NG_ROUTE_CONTAINER,
                {"has": _pair_value("path", {"pattern": "$PATH"})},
                {"not": {"has": _pair_key("redirectTo")}},
            ],
        }
    },
    emit=Emit(kind="view", name="{path}", tokens=(USER_FACING_VIEW,), path="PATH"),
    derivation=("verbatim", "path_join"),
    doc_key="angular.routes",
    required=("PATH",),
    prefix=Prefix(
        rules=(
            {
                "rule": {
                    "kind": "object",
                    "all": [
                        _NG_ROUTE_CONTAINER,
                        {"has": _pair_value("path", {"pattern": "$PREFIX"})},
                        {"has": _pair_key("children")},
                    ],
                }
            },
        ),
        reset_markers=("/",),
    ),
)


def _angularjs_di(service: str) -> dict[str, Any]:
    return _orm_program_contains(
        {
            "any": [
                {"kind": "formal_parameters", "has": {"stopBy": "end", "regex": rf"^\${service}$"}},
                {"kind": "string", "regex": rf"""^['"]\${service}['"]$"""},
            ]
        }
    )


ANGULARJS_ROUTES = FrameworkModel(
    model_id="angularjs.routes",
    framework=VIEWS_FRAMEWORK,
    languages=LANGUAGES,
    binding=Binding(path_globs=("*",)),
    rule={
        "rule": {
            "kind": "call_expression",
            "any": [
                {
                    "all": [
                        _angularjs_di("routeProvider"),
                        {
                            "has": {
                                "field": "function",
                                "kind": "member_expression",
                                "all": [
                                    {"has": {"field": "object", "regex": r"^\$routeProvider\b"}},
                                    {"has": {"field": "property", "regex": "^when$"}},
                                ],
                            }
                        },
                        _orm_arg(1, {"pattern": "$PATH"}),
                    ]
                },
                {
                    "all": [
                        _angularjs_di("stateProvider"),
                        {
                            "has": {
                                "field": "function",
                                "kind": "member_expression",
                                "all": [
                                    {"has": {"field": "object", "regex": r"^\$stateProvider\b"}},
                                    {"has": {"field": "property", "regex": "^state$"}},
                                ],
                            }
                        },
                        {
                            "any": [
                                _orm_arg(2, _orm_value("url", {"pattern": "$PATH"})),
                                _orm_arg(1, _orm_value("url", {"pattern": "$PATH"})),
                            ]
                        },
                    ]
                },
            ],
        }
    },
    emit=Emit(kind="view", name="{path}", tokens=(USER_FACING_VIEW,), path="PATH"),
    derivation=("verbatim",),
    doc_key="angularjs.routes",
    required=("PATH",),
)

NEXTJS_APP_PAGE = FrameworkModel(
    model_id="nextjs.app_page",
    framework=VIEWS_FRAMEWORK,
    languages=LANGUAGES,
    binding=Binding(path_globs=_page_globs("app/page", "app/*/page")),
    rule={"rule": {"kind": "export_statement", "regex": r"^export\s+default\b"}},
    emit=Emit(kind="view", name="{path}", tokens=(USER_FACING_VIEW,)),
    derivation=("file_route",),
    doc_key="nextjs.app_page",
    file_root="next/app",
)

NEXTJS_PAGES_PAGE = FrameworkModel(
    model_id="nextjs.pages_page",
    framework=VIEWS_FRAMEWORK,
    languages=LANGUAGES,
    binding=Binding(path_globs=_page_globs("pages/*")),
    rule={"rule": {"kind": "export_statement", "regex": r"^export\s+default\b"}},
    emit=Emit(kind="view", name="{path}", tokens=(USER_FACING_VIEW,)),
    derivation=("file_route",),
    doc_key="nextjs.pages_page",
    file_root="next/pages/page",
)

_PINIA_MODULES = ("pinia",)
PINIA_STORE = FrameworkModel(
    model_id="pinia.store",
    framework=VIEWS_FRAMEWORK,
    languages=LANGUAGES,
    binding=Binding(imports=_PINIA_MODULES, global_functions=("require",)),
    rule={
        "rule": {
            "all": [
                _module_in_program(_PINIA_MODULES),
                {
                    "any": [
                        _orm_func(r"^(?:\w+\.)?defineStore$", _orm_arg(1, {"not": {"kind": "object"}, "pattern": "$ID"})),
                        _orm_func(r"^(?:\w+\.)?defineStore$", _orm_arg(1, _orm_value("id", {"pattern": "$ID"}))),
                    ]
                },
            ]
        }
    },
    emit=Emit(kind="store", name="{ID}", tokens=(CLIENT_STATE,)),
    derivation=("verbatim",),
    doc_key="pinia.store",
    required=("ID",),
)

_SVELTE_STORE_MODULES = ("svelte/store",)
SVELTE_STORE = FrameworkModel(
    model_id="svelte.store",
    framework=VIEWS_FRAMEWORK,
    languages=LANGUAGES,
    binding=Binding(imports=_SVELTE_STORE_MODULES, global_functions=("require",)),
    rule={
        "rule": {
            "kind": "variable_declarator",
            "all": [
                _module_in_program(_SVELTE_STORE_MODULES),
                {
                    "inside": {
                        "any": [{"kind": "lexical_declaration"}, {"kind": "variable_declaration"}],
                        "inside": {
                            "any": [
                                {"kind": "program"},
                                {"kind": "export_statement", "inside": {"kind": "program"}},
                            ]
                        },
                    }
                },
                {"has": {"field": "name", "kind": "identifier", "pattern": "$NAME"}},
                {"has": {"field": "value", **_orm_func(r"^(?:\w+\.)?(?:writable|readable|derived)$")}},
            ],
        }
    },
    emit=Emit(kind="store", name="{NAME}", tokens=(CLIENT_STATE,), declaration="NAME"),
    derivation=("verbatim",),
    doc_key="svelte.store",
)


MESSAGING_FRAMEWORK = "messaging"
AUTH_FRAMEWORK = "auth"
PUBLISHED_EVENT = "published_event"
CONSUMED_EVENT = "consumed_event"
ACCESS_CONTROL = "access_control"
_AUTH_TOKENS = (AUTHORIZATION, ACCESS_CONTROL)


def _nest_named_decorator(names: str, arg_rule: dict[str, Any]) -> dict[str, Any]:
    """A NestJS decorator matching ``names`` (or an ESM import alias of one) whose call meets ``arg_rule``."""
    return {
        "all": [
            {"kind": "decorator"},
            arg_rule,
            {
                "any": [
                    {
                        "inside": {
                            "kind": "program",
                            "stopBy": "end",
                            "has": {
                                "kind": "import_specifier",
                                "stopBy": "end",
                                "all": [
                                    {"has": {"field": "alias", "pattern": "$D"}},
                                    {"has": {"field": "name", "regex": names}},
                                ],
                            },
                        }
                    },
                    {"has": {"kind": "call_expression", "has": {"field": "function", "regex": names}}},
                ]
            },
        ]
    }


_NEST_PATTERN_DECORATOR = _nest_named_decorator(
    "^(?:MessagePattern|EventPattern)$",
    {"any": [{"pattern": "@$D($PATTERN)"}, {"pattern": "@$D($PATTERN, $$$)"}]},
)

NESTJS_PATTERN = FrameworkModel(
    model_id="nestjs.pattern",
    framework=MESSAGING_FRAMEWORK,
    languages=frozenset({"typescript", "tsx"}),
    binding=Binding(imports=("@nestjs/microservices",)),
    rule={
        "rule": {
            "kind": "method_definition",
            "all": [
                {"has": {"field": "name", "pattern": "$FN"}},
                {"follows": {"stopBy": {"not": {"kind": "decorator"}}, **_NEST_PATTERN_DECORATOR}},
            ],
        }
    },
    emit=Emit(kind="event", name="{PATTERN}", tokens=(CONSUMED_EVENT,), declaration="FN"),
    doc_key="nestjs.pattern",
    required=("PATTERN",),
)

_NEST_CLIENT_TYPES = (
    r"^:\s*(?:ClientProxy|ClientKafka|ClientRMQ|ClientRedis|ClientMqtt|ClientNats|ClientTcp)$"
)
_NEST_CLIENT_FACTORY = _orm_func(r"^ClientProxyFactory\.create$")
_NEST_CLIENT_MEMBER_DECL = {
    "any": [
        {"kind": "required_parameter"},
        {"kind": "optional_parameter"},
        {"kind": "public_field_definition"},
    ],
    "all": [
        {
            "any": [
                {"has": {"field": "pattern", "pattern": "$CLIENT"}},
                {"has": {"field": "name", "pattern": "$CLIENT"}},
            ]
        },
        {
            "any": [
                {"has": {"field": "type", "regex": _NEST_CLIENT_TYPES}},
                {"has": {"field": "value", **_NEST_CLIENT_FACTORY}},
            ]
        },
    ],
}
_NEST_CLIENT_LOCAL_DECL = {
    "any": [
        {
            "kind": "variable_declarator",
            "all": [
                {"has": {"field": "name", "pattern": "$CLIENT"}},
                {
                    "any": [
                        {"has": {"field": "value", **_NEST_CLIENT_FACTORY}},
                        {"has": {"field": "type", "regex": _NEST_CLIENT_TYPES}},
                    ]
                },
            ],
        },
        {
            "any": [{"kind": "required_parameter"}, {"kind": "optional_parameter"}],
            "all": [
                {"has": {"field": "pattern", "pattern": "$CLIENT"}},
                {"has": {"field": "type", "regex": _NEST_CLIENT_TYPES}},
            ],
        },
    ]
}
_NEST_CLIENT_RECEIVER = {
    "any": [
        {
            "kind": "member_expression",
            "all": [
                {"has": {"field": "object", "kind": "this"}},
                {"has": {"field": "property", "pattern": "$CLIENT"}},
                {
                    "inside": {
                        "stopBy": "end",
                        "kind": "class_declaration",
                        "has": {"stopBy": "end", **_NEST_CLIENT_MEMBER_DECL},
                    }
                },
            ],
        },
        {
            "all": [
                {"kind": "identifier", "pattern": "$CLIENT"},
                _orm_program_contains(_NEST_CLIENT_LOCAL_DECL),
            ]
        },
        _NEST_CLIENT_FACTORY,
    ]
}

NESTJS_CLIENT_PROXY = FrameworkModel(
    model_id="nestjs.client_proxy",
    framework=MESSAGING_FRAMEWORK,
    languages=frozenset({"typescript", "tsx"}),
    binding=Binding(imports=("@nestjs/microservices",)),
    rule={
        "rule": {
            "kind": "call_expression",
            "all": [
                _js_method(_NEST_CLIENT_RECEIVER, "^(?:send|emit)$"),
                _orm_arg(1, {"pattern": "$PATTERN"}),
            ],
        }
    },
    emit=Emit(kind="event", name="{PATTERN}", tokens=(PUBLISHED_EVENT,)),
    doc_key="nestjs.client_proxy",
    required=("PATTERN",),
)

_NEST_GUARDS_DECORATOR = _nest_named_decorator(
    "^UseGuards$",
    {"any": [{"pattern": "@$D($G)"}, {"pattern": "@$D($G, $$$)"}]},
)

NESTJS_GUARDS = FrameworkModel(
    model_id="nestjs.guards",
    framework=AUTH_FRAMEWORK,
    languages=frozenset({"typescript", "tsx"}),
    binding=Binding(imports=("@nestjs/common",)),
    rule={
        "rule": {
            "any": [
                {
                    "kind": "method_definition",
                    "follows": {"stopBy": {"not": {"kind": "decorator"}}, **_NEST_GUARDS_DECORATOR},
                },
                {"kind": "class_declaration", "has": _NEST_GUARDS_DECORATOR},
                {"kind": "export_statement", "has": _NEST_GUARDS_DECORATOR},
            ]
        }
    },
    emit=Emit(kind="augment", augment=_AUTH_TOKENS),
    doc_key="nestjs.guards",
)


MODELS: tuple[FrameworkModel, ...] = (
    NODE_HTTP_SERVER,
    EXPRESS_ROUTE,
    EXPRESS_ROUTE_CHAIN,
    NESTJS_CONTROLLER,
    NEXTJS_APP_ROUTE,
    NEXTJS_PAGES_API,
    SVELTEKIT_SERVER,
    ASTRO_ENDPOINT,
    _typeorm("typeorm.entity", "table"),
    _typeorm("typeorm.model", "entity"),
    _typeorm("typeorm.snake_case_table", "default"),
    _sequelize("sequelize.define", "table"),
    _sequelize("sequelize.frozen_table", "verbatim"),
    _sequelize("sequelize.model", "entity"),
    _sequelize("sequelize.pluralised_table", "default"),
    _mongoose("mongoose.model", "table"),
    _mongoose("mongoose.entity", "entity"),
    _mongoose("mongoose.pluralised_collection", "default"),
    FETCH_HTTP,
    AXIOS_HTTP,
    ANGULAR_HTTP,
    JQUERY_HTTP,
    ANGULARJS_HTTP,
    NODE_HTTP_CLIENT,
    REACT_ROUTER_OBJECTS,
    REACT_ROUTER_JSX,
    REACT_ROUTER_FRAMEWORK,
    VUE_ROUTER_ROUTES,
    ANGULAR_ROUTES,
    ANGULARJS_ROUTES,
    NEXTJS_APP_PAGE,
    NEXTJS_PAGES_PAGE,
    PINIA_STORE,
    SVELTE_STORE,
    NESTJS_PATTERN,
    NESTJS_CLIENT_PROXY,
    NESTJS_GUARDS,
)

__all__ = ["FRAMEWORK", "LANGUAGES", "MODELS"]
