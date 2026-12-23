"""Java and Kotlin endpoint models (P06-68, SPEC_25 S25.64): Spring MVC annotations.

Each model is data for the engine in ``stage1_bindings``. A file is bound by an import of
``org.springframework.web.bind.annotation`` (the package or one of its annotations) that the code index read. An
ast-grep rule is compiled for one grammar, so each construct has a Java model and a Kotlin model.

The class or interface ``@RequestMapping`` is the same-file prefix of its handler methods. A path given as an array
(``{"/a", "/b"}`` in Java, ``["/a", "/b"]`` in Kotlin) yields one item per path; a ``method`` array of a method's
``@RequestMapping`` yields one item per method (matched on each element), and without ``method`` the mapping answers
every method (``ANY``).

Not modelled: functional endpoints (``RouterFunction``, WebMvc.fn / WebFlux.fn), a prefix inherited from another file,
Quarkus and Ktor (below the S25.64 threshold).

Persistence models (P06-70, SPEC_25 S25.66, family ``db_jvm``), bound by an import of ``jakarta.persistence`` /
``javax.persistence`` (JPA) or ``org.springframework.data`` (Spring Data), follow table-name rule T:

- an ``@Entity`` with ``@Table(name = "x")`` is the decided table ``x`` (T.1); without a table name its table is the
  entity name, ``@Entity(name = "X")`` or else the class name as written (T.2, decided);
- an ``@Embeddable`` is an ``entity``; an interface that extends ``*Repository<Entity, ID>`` is a ``repository`` whose
  member is the entity type.

Columns are the persistent fields (Kotlin: the ``val`` / ``var`` constructor parameters, then the body properties) in
source order, ``@Column(name = "c")`` in place of the field name; ``static`` and ``transient`` fields, ``@Transient``,
``@OneToMany`` and ``@ManyToMany`` are not columns. At most ``MAX_COLUMNS`` of them (per list in Kotlin) are read.
Not read: ``persistence.xml``, an ``orm.xml`` mapping, a naming strategy, Spring Data JDBC, MongoDB ``@Document``.
"""

from __future__ import annotations

from typing import Any

from .stage1_models import Binding, Emit, FrameworkModel, Prefix
from .stage1_parsers_base import AUTHORIZATION, DOMAIN_ENTITY, INBOUND_PORT, OUTBOUND_CALL, PERSISTENCE

FRAMEWORK = "web_jvm"
DB_FRAMEWORK = "db_jvm"
MAX_COLUMNS = 32
JAVA = frozenset({"java"})
KOTLIN = frozenset({"kotlin"})

MAPPING_VERBS = {
    "GetMapping": "GET",
    "PostMapping": "POST",
    "PutMapping": "PUT",
    "DeleteMapping": "DELETE",
    "PatchMapping": "PATCH",
}
_METHODS = ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE")
# ``method = RequestMethod.GET`` or, statically imported, ``method = GET``; without ``method``: every method.
REQUEST_METHODS = {**{f"RequestMethod.{m}": m for m in _METHODS}, **{m: m for m in _METHODS}, "ANY": "ANY"}
_BINDING = Binding(imports=("org.springframework.web.bind.annotation",))
_REQUEST_MAPPING = "^RequestMapping$"
_NAMED_ARGUMENT = "^\\w+\\s*="


def _words(words: Any) -> str:
    return "^(" + "|".join(sorted(words)) + ")$"


# --- Java: ``@Name`` (``marker_annotation``) or ``@Name(...)`` (``annotation``) in the declaration's ``modifiers`` ---
def _java_path(capture: str) -> dict[str, Any]:
    """The path of a Java annotation: its first, unnamed argument or its ``value`` / ``path`` element."""
    return {
        "any": [
            {
                "has": {
                    "field": "arguments",
                    "has": {"nthChild": 1, "not": {"kind": "element_value_pair"}, "pattern": f"${capture}"},
                }
            },
            {
                "has": {
                    "field": "arguments",
                    "has": {
                        "kind": "element_value_pair",
                        "all": [
                            {"has": {"field": "key", "regex": "^(value|path)$"}},
                            {"has": {"field": "value", "pattern": f"${capture}"}},
                        ],
                    },
                }
            },
        ]
    }


_HAS_JAVA_METHOD = {
    "has": {"field": "arguments", "has": {"kind": "element_value_pair", "has": {"field": "key", "regex": "^method$"}}}
}


def _java_annotation(names: str, verb: str = "", without: dict[str, Any] | None = None) -> dict[str, Any]:
    """A Java annotation named one of ``names`` (a regex), its name captured as ``$<verb>`` when given, its path (when
    it has one) as ``$PATH``; an annotation with arguments must not meet ``without``."""
    name: dict[str, Any] = {"field": "name", "regex": names, **({"pattern": f"${verb}"} if verb else {})}
    rules: list[dict[str, Any]] = [{"has": name}, {"any": [_java_path("PATH"), {"kind": "annotation"}]}]
    if without is not None:
        rules.insert(1, {"not": without})
    return {"any": [{"kind": "marker_annotation", "has": name}, {"kind": "annotation", "all": rules}]}


def _java_method(annotation: dict[str, Any]) -> dict[str, Any]:
    """A method whose annotations hold ``annotation``; its name is captured as ``$FN``."""
    return {
        "kind": "method_declaration",
        "all": [{"has": {"field": "name", "pattern": "$FN"}}, {"has": {"kind": "modifiers", "has": annotation}}],
    }


def _java_method_element() -> dict[str, Any]:
    """One element of ``method = X`` / ``method = {X, Y}`` of a method's ``@RequestMapping`` (captured as ``$M``)."""
    pair = {"kind": "element_value_pair", "has": {"field": "key", "regex": "^method$"}}
    return {
        "all": [
            {"pattern": "$M", "not": {"kind": "element_value_array_initializer"}},
            {
                "any": [
                    {"inside": {**pair, "field": "value"}},
                    {"inside": {"kind": "element_value_array_initializer", "inside": pair}},
                ]
            },
            {
                "inside": {
                    "stopBy": "end",
                    "kind": "annotation",
                    "all": [
                        {"has": {"field": "name", "regex": _REQUEST_MAPPING}},
                        {"any": [_java_path("PATH"), {"kind": "annotation"}]},
                    ],
                    "inside": {
                        "kind": "modifiers",
                        "inside": {"kind": "method_declaration", "has": {"field": "name", "pattern": "$FN"}},
                    },
                }
            },
        ]
    }


_JAVA_PREFIX = Prefix(
    rules=(
        {
            "rule": {
                "any": [{"kind": "class_declaration"}, {"kind": "interface_declaration"}],
                "has": {
                    "kind": "modifiers",
                    "has": {
                        "kind": "annotation",
                        "all": [{"has": {"field": "name", "regex": _REQUEST_MAPPING}}, _java_path("PREFIX")],
                    },
                },
            }
        },
    ),
)


# --- Kotlin: ``@Name`` (a ``user_type``) or ``@Name(...)`` (a ``constructor_invocation``) in ``modifiers``; an
# argument (``value_argument``) is named when it starts with ``name =`` ---
def _kotlin_path(capture: str) -> dict[str, Any]:
    """The path of a Kotlin annotation: its first, unnamed argument or its ``value`` / ``path`` argument."""
    return {
        "has": {
            "kind": "value_arguments",
            "any": [
                {
                    "has": {
                        "kind": "value_argument",
                        "nthChild": 1,
                        "not": {"regex": _NAMED_ARGUMENT},
                        "has": {"nthChild": 1, "pattern": f"${capture}"},
                    }
                },
                {
                    "has": {
                        "kind": "value_argument",
                        "regex": "^(value|path)\\s*=",
                        "has": {"nthChild": 2, "pattern": f"${capture}"},
                    }
                },
            ],
        }
    }


_HAS_KOTLIN_METHOD = {"has": {"kind": "value_arguments", "has": {"kind": "value_argument", "regex": "^method\\s*="}}}


def _kotlin_annotation(names: str, verb: str = "", without: dict[str, Any] | None = None) -> dict[str, Any]:
    name: dict[str, Any] = {"kind": "user_type", "regex": names, **({"pattern": f"${verb}"} if verb else {})}
    rules: list[dict[str, Any]] = [{"has": name}, {"any": [_kotlin_path("PATH"), {"kind": "constructor_invocation"}]}]
    if without is not None:
        rules.insert(1, {"not": without})
    return {
        "kind": "annotation",
        "any": [{"has": name}, {"has": {"kind": "constructor_invocation", "all": rules}}],
    }


def _kotlin_function(annotation: dict[str, Any]) -> dict[str, Any]:
    return {
        "kind": "function_declaration",
        "all": [
            {"has": {"kind": "simple_identifier", "pattern": "$FN"}},
            {"has": {"kind": "modifiers", "has": annotation}},
        ],
    }


def _kotlin_method_element() -> dict[str, Any]:
    argument = {"kind": "value_argument", "regex": "^method\\s*="}
    return {
        "all": [
            {"pattern": "$M", "not": {"kind": "collection_literal"}},
            {
                "any": [
                    {"nthChild": 2, "inside": argument},
                    {"inside": {"kind": "collection_literal", "inside": argument}},
                ]
            },
            {
                "inside": {
                    "stopBy": "end",
                    "kind": "constructor_invocation",
                    "all": [
                        {"has": {"kind": "user_type", "regex": _REQUEST_MAPPING}},
                        {"any": [_kotlin_path("PATH"), {"kind": "constructor_invocation"}]},
                    ],
                    "inside": {
                        "kind": "annotation",
                        "inside": {
                            "kind": "modifiers",
                            "inside": {
                                "kind": "function_declaration",
                                "has": {"kind": "simple_identifier", "pattern": "$FN"},
                            },
                        },
                    },
                }
            },
        ]
    }


_KOTLIN_PREFIX = Prefix(
    rules=(
        {
            "rule": {
                "kind": "class_declaration",
                "has": {
                    "kind": "modifiers",
                    "has": {
                        "kind": "annotation",
                        "has": {
                            "kind": "constructor_invocation",
                            "all": [{"has": {"kind": "user_type", "regex": _REQUEST_MAPPING}}, _kotlin_path("PREFIX")],
                        },
                    },
                },
            }
        },
    ),
)


def _mapping(model_id: str, languages: frozenset[str], rule: dict[str, Any], prefix: Prefix) -> FrameworkModel:
    """``@GetMapping`` .. ``@PatchMapping``: the verb is the annotation's; without a path, the class prefix."""
    return FrameworkModel(
        model_id=model_id,
        framework=FRAMEWORK,
        languages=languages,
        binding=_BINDING,
        rule={"rule": rule},
        emit=Emit(
            kind="endpoint",
            name="{verb} {path}",
            tokens=(INBOUND_PORT,),
            path="PATH",
            verb_capture="VERB",
            declaration="FN",
        ),
        derivation=("verb_table", "path_join", "documented_default"),
        doc_key="spring.mapping",
        required=("PATH",),
        prefix=prefix,
        verb_table=MAPPING_VERBS,
        defaults={"PATH": ""},
    )


def _request_mapping(model_id: str, languages: frozenset[str], rule: dict[str, Any], prefix: Prefix) -> FrameworkModel:
    """A method's ``@RequestMapping``: one item per element of ``method``; without ``method``, every method."""
    return FrameworkModel(
        model_id=model_id,
        framework=FRAMEWORK,
        languages=languages,
        binding=_BINDING,
        rule={"rule": rule},
        emit=Emit(
            kind="endpoint",
            name="{verb} {path}",
            tokens=(INBOUND_PORT,),
            path="PATH",
            verb_capture="M",
            declaration="FN",
        ),
        derivation=("verb_table", "path_join", "documented_default"),
        doc_key="spring.request_mapping",
        required=("PATH",),
        prefix=prefix,
        verb_table=REQUEST_METHODS,
        defaults={"PATH": "", "M": "ANY"},
    )


SPRING_MAPPING = _mapping(
    "spring.mapping", JAVA, _java_method(_java_annotation(_words(MAPPING_VERBS), "VERB")), _JAVA_PREFIX
)
SPRING_MAPPING_KOTLIN = _mapping(
    "spring.mapping.kotlin", KOTLIN, _kotlin_function(_kotlin_annotation(_words(MAPPING_VERBS), "VERB")), _KOTLIN_PREFIX
)
SPRING_REQUEST_MAPPING = _request_mapping(
    "spring.request_mapping",
    JAVA,
    {"any": [_java_method_element(), _java_method(_java_annotation(_REQUEST_MAPPING, without=_HAS_JAVA_METHOD))]},
    _JAVA_PREFIX,
)
SPRING_REQUEST_MAPPING_KOTLIN = _request_mapping(
    "spring.request_mapping.kotlin",
    KOTLIN,
    {
        "any": [
            _kotlin_method_element(),
            _kotlin_function(_kotlin_annotation(_REQUEST_MAPPING, without=_HAS_KOTLIN_METHOD)),
        ]
    },
    _KOTLIN_PREFIX,
)

# --- Persistence (db_jvm) ------------------------------------------------------------------------------------------
_JPA_BINDING = Binding(imports=("jakarta.persistence", "javax.persistence"))
_SPRING_DATA_BINDING = Binding(imports=("org.springframework.data",))
_JPA = "^((jakarta|javax)\\.persistence\\.)?"
_NOT_COLUMN = _JPA + "(Transient|OneToMany|ManyToMany)$"
JAVA_COLUMNS = tuple(f"C{n}" for n in range(1, MAX_COLUMNS + 1))
KOTLIN_PARAMETERS = tuple(f"P{n}" for n in range(1, MAX_COLUMNS + 1))
KOTLIN_PROPERTIES = tuple(f"F{n}" for n in range(1, MAX_COLUMNS + 1))
# What a persistence model emits, by rule T: (kind, name, tokens, required captures).
_DB_EMITS: dict[str, tuple[str, str, tuple[str, ...], tuple[str, ...]]] = {
    "table": ("table", "{TABLE}", (PERSISTENCE, DOMAIN_ENTITY), ("TABLE",)),  # T.1
    "class_table": ("table", "{NAME}", (PERSISTENCE, DOMAIN_ENTITY), ()),  # T.2: the class name as written
    "entity": ("entity", "{NAME}", (DOMAIN_ENTITY,), ()),
}


def _columns(
    captures: tuple[str, ...], container: dict[str, Any], column: dict[str, Any], name: Any, fallback: str
) -> list[dict[str, Any]]:
    """Per capture: the name (``name(capture)``) of the n-th child of ``container`` that meets ``column``, or nothing
    when there is none (``fallback`` is the kind of the node the rule matches)."""
    return [
        {
            "any": [
                {
                    "has": {
                        **container,
                        "has": {"all": [column, {"nthChild": {"position": n, "ofRule": column}}, name(c)]},
                    }
                },
                {"kind": fallback},
            ]
        }
        for n, c in enumerate(captures, 1)
    ]


def _db_model(
    model_id: str,
    languages: frozenset[str],
    rule: dict[str, Any],
    emits: str,
    doc_key: str,
    members: tuple[str, ...],
) -> FrameworkModel:
    kind, name, tokens, required = _DB_EMITS[emits]
    return FrameworkModel(
        model_id=model_id,
        framework=DB_FRAMEWORK,
        languages=languages,
        binding=_JPA_BINDING,
        rule={"rule": rule},
        emit=Emit(kind=kind, name=name, tokens=tokens, members=members, declaration="NAME"),
        doc_key=doc_key,
        required=required,
    )


# Java: an annotation of the declaration's ``modifiers``; ``key = value`` is an ``element_value_pair``.
def _java_annotated(names: str, *rules: dict[str, Any]) -> dict[str, Any]:
    """The declaration's ``modifiers`` hold an annotation named one of ``names`` (a regex) that meets ``rules``."""
    name = {"has": {"field": "name", "regex": names}}
    if rules:
        return {"has": {"kind": "modifiers", "has": {"kind": "annotation", "all": [name, *rules]}}}
    return {
        "has": {
            "kind": "modifiers",
            "has": {"any": [{"kind": "marker_annotation", **name}, {"kind": "annotation", **name}]},
        }
    }


def _java_element(key: str, capture: str = "") -> dict[str, Any]:
    """The annotation's ``key = <value>``, the value captured as ``$capture`` when given."""
    rules: list[dict[str, Any]] = [{"has": {"field": "key", "regex": f"^{key}$"}}]
    if capture:
        rules.append({"has": {"field": "value", "pattern": f"${capture}"}})
    return {"has": {"field": "arguments", "has": {"kind": "element_value_pair", "all": rules}}}


_JAVA_COLUMN = {
    "kind": "field_declaration",
    "not": {
        "has": {
            "kind": "modifiers",
            "any": [
                {"regex": "(^|\\s)(static|transient)(\\s|$)"},
                {
                    "has": {
                        "any": [{"kind": "marker_annotation"}, {"kind": "annotation"}],
                        "has": {"field": "name", "regex": _NOT_COLUMN},
                    }
                },
            ],
        }
    },
}


def _java_column_name(capture: str) -> dict[str, Any]:
    return {
        "any": [
            _java_annotated(_JPA + "Column$", _java_element("name", capture)),
            {"has": {"field": "declarator", "has": {"field": "name", "pattern": f"${capture}"}}},
        ]
    }


def _java_class(*rules: dict[str, Any]) -> dict[str, Any]:
    columns = _columns(JAVA_COLUMNS, {"field": "body"}, _JAVA_COLUMN, _java_column_name, "class_declaration")
    return {"kind": "class_declaration", "all": [{"has": {"field": "name", "pattern": "$NAME"}}, *rules, *columns]}


_JAVA_ENTITY = _java_annotated(_JPA + "Entity$")
_JAVA_NAMED = [
    _java_annotated(_JPA + "Table$", _java_element("name", "TABLE")),
    _java_annotated(_JPA + "Entity$", _java_element("name", "TABLE")),
]
_JAVA_HAS_NAME = [
    _java_annotated(_JPA + "Table$", _java_element("name")),
    _java_annotated(_JPA + "Entity$", _java_element("name")),
]


# Kotlin: an annotation is a ``user_type`` or a ``constructor_invocation``; ``key = value`` is a ``value_argument``.
def _kotlin_annotated(names: str, key: str = "", capture: str = "") -> dict[str, Any]:
    """The declaration's ``modifiers`` hold an annotation named one of ``names`` (a regex); with ``key``, one with the
    argument ``key = <value>``, the value captured as ``$capture`` when given."""
    user_type = {"has": {"kind": "user_type", "regex": names}}
    if key:
        argument: dict[str, Any] = {"kind": "value_argument", "regex": f"^{key}\\s*="}
        if capture:
            argument["has"] = {"nthChild": 2, "pattern": f"${capture}"}
        invocation = {
            "kind": "constructor_invocation",
            "all": [user_type, {"has": {"kind": "value_arguments", "has": argument}}],
        }
        annotation: dict[str, Any] = {"kind": "annotation", "has": invocation}
    else:
        annotation = {
            "kind": "annotation",
            "any": [user_type, {"has": {"kind": "constructor_invocation", **user_type}}],
        }
    return {"has": {"kind": "modifiers", "has": annotation}}


_KOTLIN_PARAMETER = {
    "kind": "class_parameter",
    "has": {"kind": "binding_pattern_kind"},
    "not": _kotlin_annotated(_NOT_COLUMN),
}
_KOTLIN_PROPERTY = {"kind": "property_declaration", "not": _kotlin_annotated(_NOT_COLUMN)}


def _kotlin_column_name(identifier: dict[str, Any]) -> Any:
    def name(capture: str) -> dict[str, Any]:
        return {"any": [_kotlin_annotated(_JPA + "Column$", "name", capture), identifier(capture)]}

    return name


def _kotlin_class(*rules: dict[str, Any]) -> dict[str, Any]:
    parameters = _columns(
        KOTLIN_PARAMETERS,
        {"kind": "primary_constructor"},
        _KOTLIN_PARAMETER,
        _kotlin_column_name(lambda c: {"has": {"kind": "simple_identifier", "pattern": f"${c}"}}),
        "class_declaration",
    )
    properties = _columns(
        KOTLIN_PROPERTIES,
        {"kind": "class_body"},
        _KOTLIN_PROPERTY,
        _kotlin_column_name(
            lambda c: {
                "has": {"kind": "variable_declaration", "has": {"kind": "simple_identifier", "pattern": f"${c}"}}
            }
        ),
        "class_declaration",
    )
    return {
        "kind": "class_declaration",
        "all": [{"has": {"kind": "type_identifier", "pattern": "$NAME"}}, *rules, *parameters, *properties],
    }


_KOTLIN_ENTITY = _kotlin_annotated(_JPA + "Entity$")
_KOTLIN_NAMED = [
    _kotlin_annotated(_JPA + "Table$", "name", "TABLE"),
    _kotlin_annotated(_JPA + "Entity$", "name", "TABLE"),
]
_KOTLIN_HAS_NAME = [_kotlin_annotated(_JPA + "Table$", "name"), _kotlin_annotated(_JPA + "Entity$", "name")]
_KOTLIN_MEMBERS = KOTLIN_PARAMETERS + KOTLIN_PROPERTIES

# ``@Table(name = "x")``, else ``@Entity(name = "X")``: the literal table name.
JPA_ENTITY = _db_model(
    "jpa.entity", JAVA, _java_class(_JAVA_ENTITY, {"any": _JAVA_NAMED}), "table", "jpa.table", JAVA_COLUMNS
)
JPA_ENTITY_KOTLIN = _db_model(
    "jpa.entity.kotlin",
    KOTLIN,
    _kotlin_class(_KOTLIN_ENTITY, {"any": _KOTLIN_NAMED}),
    "table",
    "jpa.table",
    _KOTLIN_MEMBERS,
)
# No table or entity name: the entity name is the class name, and the table name the entity name.
JPA_ENTITY_DEFAULT = _db_model(
    "jpa.entity_default",
    JAVA,
    _java_class(_JAVA_ENTITY, {"not": {"any": _JAVA_HAS_NAME}}),
    "class_table",
    "jpa.entity",
    JAVA_COLUMNS,
)
JPA_ENTITY_DEFAULT_KOTLIN = _db_model(
    "jpa.entity_default.kotlin",
    KOTLIN,
    _kotlin_class(_KOTLIN_ENTITY, {"not": {"any": _KOTLIN_HAS_NAME}}),
    "class_table",
    "jpa.entity",
    _KOTLIN_MEMBERS,
)
JPA_EMBEDDABLE = _db_model(
    "jpa.embeddable", JAVA, _java_class(_java_annotated(_JPA + "Embeddable$")), "entity", "jpa.embeddable", JAVA_COLUMNS
)
JPA_EMBEDDABLE_KOTLIN = _db_model(
    "jpa.embeddable.kotlin",
    KOTLIN,
    _kotlin_class(_kotlin_annotated(_JPA + "Embeddable$")),
    "entity",
    "jpa.embeddable",
    _KOTLIN_MEMBERS,
)


def _repository(model_id: str, languages: frozenset[str], rule: dict[str, Any]) -> FrameworkModel:
    """An interface that extends ``*Repository<Entity, ID>``: a ``repository`` whose member is the entity type."""
    return FrameworkModel(
        model_id=model_id,
        framework=DB_FRAMEWORK,
        languages=languages,
        binding=_SPRING_DATA_BINDING,
        rule={"rule": rule},
        emit=Emit(kind="repository", name="{NAME}", tokens=(PERSISTENCE,), members=("ENTITY",), declaration="NAME"),
        doc_key="spring_data.repository",
    )


_REPOSITORY = "Repository$"
SPRING_DATA_REPOSITORY = _repository(
    "spring_data.repository",
    JAVA,
    {
        "kind": "interface_declaration",
        "all": [
            {"has": {"field": "name", "pattern": "$NAME"}},
            {
                "has": {
                    "kind": "extends_interfaces",
                    "has": {
                        "kind": "type_list",
                        "has": {
                            "kind": "generic_type",
                            "all": [
                                {
                                    "has": {
                                        "any": [{"kind": "type_identifier"}, {"kind": "scoped_type_identifier"}],
                                        "regex": _REPOSITORY,
                                    }
                                },
                                {"has": {"kind": "type_arguments", "has": {"nthChild": 1, "pattern": "$ENTITY"}}},
                            ],
                        },
                    },
                }
            },
        ],
    },
)
SPRING_DATA_REPOSITORY_KOTLIN = _repository(
    "spring_data.repository.kotlin",
    KOTLIN,
    {
        "kind": "class_declaration",
        "all": [
            {"regex": "^[^{]*\\binterface\\s"},
            {"has": {"kind": "type_identifier", "pattern": "$NAME"}},
            {
                "has": {
                    "kind": "delegation_specifier",
                    "has": {
                        "kind": "user_type",
                        "all": [
                            {"has": {"kind": "type_identifier", "regex": _REPOSITORY}},
                            {"has": {"kind": "type_arguments", "has": {"nthChild": 1, "pattern": "$ENTITY"}}},
                        ],
                    },
                }
            },
        ],
    },
)

_JVM_HTTP_VERBS = {
    **{method: method for method in (*_METHODS, "ANY")},
    **{method.lower(): method for method in _METHODS},
    **{f"HttpMethod.{method}": method for method in _METHODS},
    **{f"org.springframework.http.HttpMethod.{method}": method for method in _METHODS},
}
_REST_TEMPLATE_METHODS = {
    "getForObject": "GET",
    "getForEntity": "GET",
    "headForHeaders": "HEAD",
    "optionsForAllow": "OPTIONS",
    "postForObject": "POST",
    "postForEntity": "POST",
    "postForLocation": "POST",
    "patchForObject": "PATCH",
    "put": "PUT",
    "delete": "DELETE",
}
_HTTP_EXCHANGE_VERBS = {**{method.title() + "Exchange": method for method in _METHODS}, "HttpExchange": "ANY"}


def _jvm_arg(java: bool, position: int, rule: dict[str, Any]) -> dict[str, Any]:
    if java:
        return {"has": {"field": "arguments", "has": {"nthChild": position, **rule}}}
    return {
        "has": {
            "kind": "call_suffix",
            "has": {
                "kind": "value_arguments",
                "has": {
                    "kind": "value_argument",
                    "nthChild": position,
                    "has": {"nthChild": 1, **rule},
                },
            },
        }
    }


def _jvm_call(java: bool, name: dict[str, Any], receiver: dict[str, Any], *rules: dict[str, Any]) -> dict[str, Any]:
    if java:
        return {
            "kind": "method_invocation",
            "all": [
                {"has": {"field": "name", **name}},
                {"has": {"field": "object", **receiver}},
                *rules,
            ],
        }
    return {
        "kind": "call_expression",
        "all": [
            {
                "has": {
                    "kind": "navigation_expression",
                    "all": [
                        {"has": {"nthChild": 1, **receiver}},
                        {"has": {"kind": "navigation_suffix", "has": {"kind": "simple_identifier", **name}}},
                    ],
                }
            },
            *rules,
        ],
    }


def _jvm_chain(rule: dict[str, Any]) -> dict[str, Any]:
    return {"any": [rule, {"has": {"stopBy": "end", **rule}}]}


def _jvm_factory(java: bool, client: str) -> dict[str, Any]:
    type_name = rf"^(?:[\w.]+\.)?{client}$"
    construction = (
        {"kind": "object_creation_expression", "has": {"field": "type", "regex": type_name}}
        if java
        else {"kind": "call_expression", "has": {"nthChild": 1, "regex": type_name}}
    )
    return {"any": [construction, _jvm_chain(_jvm_call(java, {"regex": "^(?:create|builder)$"}, {"regex": type_name}))]}


def _jvm_value(java: bool, name: str, value: dict[str, Any]) -> dict[str, Any]:
    if java:
        return {
            "kind": "variable_declarator",
            "all": [
                {"has": {"field": "name", "pattern": f"${name}"}},
                {"has": {"field": "value", **value}},
            ],
        }
    return {
        "kind": "property_declaration",
        "all": [
            {"has": {"kind": "variable_declaration", "has": {"kind": "simple_identifier", "pattern": f"${name}"}}},
            {"has": value},
        ],
    }


def _jvm_named_receiver(java: bool, client: str) -> dict[str, Any]:
    type_name = rf"^(?:[\w.]+\.)?{client}$"
    if java:
        direct_name = {"has": {"field": "name", "pattern": "$R"}}
        typed = [{"kind": "formal_parameter", "all": [direct_name, {"has": {"field": "type", "regex": type_name}}]}]
        typed.extend(
            {
                "kind": node_kind,
                "all": [
                    {"has": {"field": "type", "regex": type_name}},
                    {"has": {"kind": "variable_declarator", **direct_name}},
                ],
            }
            for node_kind in ("field_declaration", "local_variable_declaration")
        )
    else:
        typed = [
            {
                "kind": node_kind,
                "all": [
                    {"has": {"kind": "simple_identifier", "pattern": "$R"}},
                    {"has": {"kind": "user_type", "regex": type_name}},
                ],
            }
            for node_kind in ("parameter", "variable_declaration")
        ]
    return {
        "all": [
            {"pattern": "$R"},
            {
                "inside": {
                    "stopBy": "end",
                    "kind": "program" if java else "source_file",
                    "has": {
                        "stopBy": "end",
                        "any": [*typed, _jvm_value(java, "R", _jvm_factory(java, client))],
                    },
                }
            },
        ]
    }


def _jvm_receiver(java: bool, client: str) -> dict[str, Any]:
    return {
        "any": [
            _jvm_named_receiver(java, client),
            {"all": [_jvm_factory(java, client), {"pattern": "$R"}]},
        ]
    }


def _jvm_url(java: bool, capture: str) -> dict[str, Any]:
    uri = {"regex": r"^(?:java\.net\.)?URI$"}
    return {
        "any": [
            _jvm_call(java, {"regex": "^create$"}, uri, _jvm_arg(java, 1, {"pattern": f"${capture}"})),
            {"pattern": f"${capture}"},
        ]
    }


def _jvm_client_model(
    model_id: str,
    java: bool,
    binding: str,
    rule: dict[str, Any],
    verbs: dict[str, str],
    *,
    prefix: Prefix | None = None,
    defaults: dict[str, str] | None = None,
    receiver: str = "",
) -> FrameworkModel:
    return FrameworkModel(
        model_id=model_id if java else model_id + ".kotlin",
        framework="client",
        languages=JAVA if java else KOTLIN,
        binding=Binding(imports=(binding,)),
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
        derivation=("template_path", "verb_table")
        + (("path_join",) if prefix else ())
        + (("documented_default",) if defaults else ()),
        verb_table=verbs,
        doc_key=model_id,
        prefix=prefix,
        receiver=receiver,
        defaults=defaults or {},
    )


def _rest_template(java: bool) -> FrameworkModel:
    receiver = _jvm_receiver(java, "RestTemplate")
    return _jvm_client_model(
        "spring.resttemplate",
        java,
        "org.springframework.web.client",
        {
            "any": [
                _jvm_call(
                    java,
                    {"regex": _words(_REST_TEMPLATE_METHODS), "pattern": "$METHOD"},
                    receiver,
                    _jvm_arg(java, 1, _jvm_url(java, "URL")),
                ),
                _jvm_call(
                    java,
                    {"regex": "^(?:exchange|execute)$"},
                    receiver,
                    _jvm_arg(java, 1, _jvm_url(java, "URL")),
                    _jvm_arg(java, 2, {"pattern": "$METHOD"}),
                ),
            ]
        },
        {**_JVM_HTTP_VERBS, **_REST_TEMPLATE_METHODS},
    )


def _spring_builder_prefix(java: bool, client: str) -> Prefix:
    source = {
        "any": [
            _jvm_call(
                java,
                {"regex": "^create$"},
                {"regex": rf"^(?:[\w.]+\.)?{client}$"},
                _jvm_arg(java, 1, {"pattern": "$PREFIX"}),
            ),
            _jvm_call(
                java, {"regex": "^baseUrl$"}, _jvm_factory(java, client), _jvm_arg(java, 1, {"pattern": "$PREFIX"})
            ),
        ]
    }
    return Prefix(
        rules=(
            {"rule": _jvm_value(java, "R", _jvm_chain(source))},
            {"rule": {"all": [_jvm_chain(source), {"pattern": "$R"}]}},
        ),
        receiver="R",
    )


def _spring_builder(java: bool, client: str, model_id: str, package: str) -> FrameworkModel:
    receiver = _jvm_receiver(java, client)
    builder = {
        "any": [
            _jvm_call(java, {"regex": _words(method.lower() for method in _METHODS), "pattern": "$METHOD"}, receiver),
            _jvm_call(java, {"regex": "^method$"}, receiver, _jvm_arg(java, 1, {"pattern": "$METHOD"})),
        ]
    }
    return _jvm_client_model(
        model_id,
        java,
        package,
        _jvm_call(java, {"regex": "^uri$"}, builder, _jvm_arg(java, 1, _jvm_url(java, "URL"))),
        _JVM_HTTP_VERBS,
        prefix=_spring_builder_prefix(java, client),
        receiver="R",
    )


def _http_exchange_argument(java: bool, capture: str, keys: str, positional: bool = False) -> dict[str, Any]:
    pattern = f"${capture}"
    if java:
        named = {
            "kind": "element_value_pair",
            "all": [
                {"has": {"field": "key", "regex": keys}},
                {"has": {"field": "value", "pattern": pattern}},
            ],
        }
        first = {"nthChild": 1, "not": {"kind": "element_value_pair"}, "pattern": pattern}
        return {"has": {"field": "arguments", "has": {"any": [named, first]} if positional else named}}
    named = {
        "kind": "value_argument",
        "all": [
            {"has": {"nthChild": 1, "regex": keys}},
            {"has": {"nthChild": 2, "pattern": pattern}},
        ],
    }
    first = {
        "kind": "value_argument",
        "nthChild": 1,
        "not": {"regex": _NAMED_ARGUMENT},
        "has": {"nthChild": 1, "pattern": pattern},
    }
    return {"has": {"kind": "value_arguments", "has": {"any": [named, first]} if positional else named}}


def _exchange_annotation(java: bool, prefix: bool) -> dict[str, Any]:
    names = "^HttpExchange$" if prefix else _words(_HTTP_EXCHANGE_VERBS)
    annotation_kind = "annotation" if java else "constructor_invocation"
    name_rule = {"field": "name"} if java else {"kind": "user_type"}
    name = {"has": {**name_rule, "regex": names}}
    url = _http_exchange_argument(java, "PREFIX" if prefix else "URL", "^(?:value|url)$", positional=True)
    method = _http_exchange_argument(java, "METHOD", "^method$")
    with_args = {
        "kind": annotation_kind,
        "all": [
            name,
            url if prefix else {"any": [url, {"kind": annotation_kind}]},
            *([] if prefix else [{"any": [method, {"has": {**name_rule, "pattern": "$METHOD"}}]}]),
        ],
    }
    marker = {"has": {**name_rule, "regex": names, "pattern": "$METHOD"}}
    annotation = (
        {"any": [with_args, {"kind": "marker_annotation", **marker}]}
        if java
        else {
            "kind": "annotation",
            "any": [{"has": with_args}, marker],
        }
    )
    if prefix:
        annotation = with_args if java else {"kind": "annotation", "has": with_args}
    return {"has": {"kind": "modifiers", "has": annotation}}


def _spring_http_exchange(java: bool) -> FrameworkModel:
    type_kind = (
        {"any": [{"kind": "class_declaration"}, {"kind": "interface_declaration"}]}
        if java
        else {"kind": "class_declaration"}
    )
    return _jvm_client_model(
        "spring.http_interface",
        java,
        "org.springframework.web.service.annotation",
        {"kind": "method_declaration" if java else "function_declaration", **_exchange_annotation(java, False)},
        {**_JVM_HTTP_VERBS, **_HTTP_EXCHANGE_VERBS},
        prefix=Prefix(rules=({"rule": {"all": [type_kind, _exchange_annotation(java, True)]}},)),
        defaults={"URL": "", "METHOD": "ANY"},
    )


def _jdk_http_request(java: bool) -> FrameworkModel:
    http_request = {"regex": r"^(?:java\.net\.http\.)?HttpRequest$"}
    builder = _jvm_call(java, {"regex": "^newBuilder$"}, http_request)
    uri = {
        "any": [
            _jvm_call(java, {"regex": "^newBuilder$"}, http_request, _jvm_arg(java, 1, _jvm_url(java, "URL"))),
            _jvm_call(java, {"regex": "^uri$"}, _jvm_chain(builder), _jvm_arg(java, 1, _jvm_url(java, "URL"))),
        ]
    }
    method = {
        "any": [
            _jvm_call(java, {"regex": _words(_METHODS), "pattern": "$METHOD"}, _jvm_chain(builder)),
            _jvm_call(java, {"regex": "^method$"}, _jvm_chain(builder), _jvm_arg(java, 1, {"pattern": "$METHOD"})),
        ]
    }
    return _jvm_client_model(
        "jdk.httpclient",
        java,
        "java.net.http",
        _jvm_call(
            java,
            {"regex": "^build$"},
            {
                "all": [
                    _jvm_chain(uri),
                    {"any": [_jvm_chain(method), _jvm_chain(builder)]},
                ]
            },
        ),
        _JVM_HTTP_VERBS,
        defaults={"METHOD": "GET"},
    )


_JVM_CLIENTS = tuple(
    model
    for java in (True, False)
    for model in (
        _rest_template(java),
        _spring_builder(java, "RestClient", "spring.restclient", "org.springframework.web.client"),
        _spring_builder(java, "WebClient", "spring.webclient", "org.springframework.web.reactive.function.client"),
        _spring_http_exchange(java),
        _jdk_http_request(java),
    )
)


MESSAGING_FRAMEWORK = "messaging"
AUTH_FRAMEWORK = "auth"
PUBLISHED_EVENT = "published_event"
CONSUMED_EVENT = "consumed_event"
ACCESS_CONTROL = "access_control"
_AUTH_TOKENS = (AUTHORIZATION, ACCESS_CONTROL)

_KAFKA_ANN_BINDING = Binding(imports=("org.springframework.kafka.annotation",))
_KAFKA_CORE_BINDING = Binding(imports=("org.springframework.kafka.core",))
_AMQP_ANN_BINDING = Binding(imports=("org.springframework.amqp.rabbit.annotation",))
_AMQP_CORE_BINDING = Binding(imports=("org.springframework.amqp",))
_SPRING_SEC_BINDING = Binding(
    imports=(
        "org.springframework.security.access",
        "jakarta.annotation.security",
        "javax.annotation.security",
    )
)


def _msg_ann_arg(java: bool, keys: str, capture: str) -> dict[str, Any]:
    """Named argument of a Java or Kotlin annotation captured as ``$<capture>``."""
    pattern = f"${capture}"
    if java:
        return {
            "has": {
                "field": "arguments",
                "has": {
                    "kind": "element_value_pair",
                    "all": [
                        {"has": {"field": "key", "regex": keys}},
                        {"has": {"field": "value", "pattern": pattern}},
                    ],
                },
            }
        }
    return {
        "has": {
            "kind": "value_arguments",
            "has": {
                "kind": "value_argument",
                "all": [
                    {"has": {"nthChild": 1, "regex": keys}},
                    {"has": {"nthChild": 2, "pattern": pattern}},
                ],
            },
        }
    }


def _msg_annotation(java: bool, names: str, *arg_branches: dict[str, Any]) -> dict[str, Any]:
    """An annotation of ``modifiers`` named ``names``, matching the first branch in ``arg_branches``."""
    if java:
        with_args: dict[str, Any] = {
            "kind": "annotation",
            "all": [
                {"has": {"field": "name", "regex": names}},
                *([{"any": [*arg_branches, {"kind": "annotation"}]}] if arg_branches else []),
            ],
        }
        if arg_branches:
            return {"has": {"kind": "modifiers", "has": with_args}}
        return {
            "has": {
                "kind": "modifiers",
                "has": {
                    "any": [
                        with_args,
                        {"kind": "marker_annotation", "has": {"field": "name", "regex": names}},
                    ]
                },
            }
        }
    with_args = {
        "kind": "constructor_invocation",
        "all": [
            {"has": {"kind": "user_type", "regex": names}},
            *([{"any": [*arg_branches, {"kind": "constructor_invocation"}]}] if arg_branches else []),
        ],
    }
    if arg_branches:
        return {"has": {"kind": "modifiers", "has": {"kind": "annotation", "has": with_args}}}
    return {
        "has": {
            "kind": "modifiers",
            "has": {
                "kind": "annotation",
                "any": [{"has": with_args}, {"has": {"kind": "user_type", "regex": names}}],
            },
        }
    }


def _msg_method(java: bool, *rules: dict[str, Any]) -> dict[str, Any]:
    if java:
        return {
            "kind": "method_declaration",
            "all": [{"has": {"field": "name", "pattern": "$FN"}}, *rules],
        }
    return {
        "kind": "function_declaration",
        "all": [{"has": {"kind": "simple_identifier", "pattern": "$FN"}}, *rules],
    }


def _msg_listener_rule(
    java: bool, listener_name: str, handler_name: str, arg_branches: tuple[dict[str, Any], ...]
) -> dict[str, Any]:
    listener = _msg_annotation(java, rf"^(?:[\w.]+\.)?{listener_name}$", *arg_branches)
    handler = _msg_annotation(java, rf"^(?:[\w.]+\.)?{handler_name}$")
    return {
        "any": [
            _msg_method(java, listener),
            _msg_method(
                java,
                handler,
                {"inside": {"stopBy": "end", "kind": "class_declaration", **listener}},
            ),
        ]
    }


def _msg_receiver(java: bool, types_regex: str) -> dict[str, Any]:
    """A Java or Kotlin receiver declared with a type matching ``types_regex`` (generics allowed) or constructed inline."""
    type_name = rf"^(?:[\w.]+\.)?(?:{types_regex})(?:<[\s\S]*>)?$"
    if java:
        direct_name = {"has": {"field": "name", "pattern": "$R"}}
        ctor = {"kind": "object_creation_expression", "has": {"field": "type", "regex": type_name}}
        decls = [
            {"kind": "formal_parameter", "all": [direct_name, {"has": {"field": "type", "regex": type_name}}]},
            *(
                {
                    "kind": node_kind,
                    "all": [
                        {"has": {"field": "type", "regex": type_name}},
                        {"has": {"kind": "variable_declarator", **direct_name}},
                    ],
                }
                for node_kind in ("field_declaration", "local_variable_declaration")
            ),
            {"kind": "variable_declarator", "all": [direct_name, {"has": {"field": "value", **ctor}}]},
        ]
        ref = {
            "any": [
                {"kind": "identifier", "pattern": "$R"},
                {
                    "kind": "field_access",
                    "all": [
                        {"has": {"field": "object", "kind": "this"}},
                        {"has": {"field": "field", "pattern": "$R"}},
                    ],
                },
            ]
        }
        return {
            "any": [
                {
                    "all": [
                        ref,
                        {"inside": {"stopBy": "end", "kind": "program", "has": {"stopBy": "end", "any": decls}}},
                    ]
                },
                ctor,
            ]
        }
    ctor = {"kind": "call_expression", "has": {"nthChild": 1, "regex": type_name}}
    decls = [
        *(
            {
                "kind": node_kind,
                "all": [
                    {"has": {"kind": "simple_identifier", "pattern": "$R"}},
                    {"has": {"kind": "user_type", "regex": type_name}},
                ],
            }
            for node_kind in ("class_parameter", "parameter", "variable_declaration")
        ),
        {
            "kind": "property_declaration",
            "all": [
                {"has": {"kind": "variable_declaration", "has": {"kind": "simple_identifier", "pattern": "$R"}}},
                {"has": ctor},
            ],
        },
    ]
    ref = {
        "any": [
            {"kind": "simple_identifier", "pattern": "$R"},
            {
                "kind": "navigation_expression",
                "all": [
                    {"has": {"nthChild": 1, "kind": "this_expression"}},
                    {"has": {"kind": "navigation_suffix", "has": {"kind": "simple_identifier", "pattern": "$R"}}},
                ],
            },
        ]
    }
    return {
        "any": [
            {
                "all": [
                    ref,
                    {"inside": {"stopBy": "end", "kind": "source_file", "has": {"stopBy": "end", "any": decls}}},
                ]
            },
            ctor,
        ]
    }


def _spring_kafka_listener(java: bool) -> FrameworkModel:
    return FrameworkModel(
        model_id="spring_kafka.listener" if java else "spring_kafka.listener.kotlin",
        framework=MESSAGING_FRAMEWORK,
        languages=JAVA if java else KOTLIN,
        binding=_KAFKA_ANN_BINDING,
        rule={
            "rule": _msg_listener_rule(
                java,
                "KafkaListener",
                "KafkaHandler",
                (_msg_ann_arg(java, "^(?:topics|topicPattern)$", "TOPIC"),),
            )
        },
        emit=Emit(kind="event", name="{TOPIC}", tokens=(CONSUMED_EVENT,), declaration="FN"),
        doc_key="spring_kafka.listener",
        required=("TOPIC",),
    )


def _spring_kafka_template(java: bool) -> FrameworkModel:
    return FrameworkModel(
        model_id="spring_kafka.template" if java else "spring_kafka.template.kotlin",
        framework=MESSAGING_FRAMEWORK,
        languages=JAVA if java else KOTLIN,
        binding=_KAFKA_CORE_BINDING,
        rule={
            "rule": _jvm_call(
                java,
                {"regex": "^send$"},
                _msg_receiver(java, "KafkaTemplate"),
                _jvm_arg(java, 1, {"pattern": "$TOPIC"}),
                _jvm_arg(java, 2, {"regex": "."}),
            )
        },
        emit=Emit(kind="event", name="{TOPIC}", tokens=(PUBLISHED_EVENT,)),
        doc_key="spring_kafka.template",
        required=("TOPIC",),
    )


def _spring_amqp_listener(java: bool) -> FrameworkModel:
    return FrameworkModel(
        model_id="spring_amqp.listener" if java else "spring_amqp.listener.kotlin",
        framework=MESSAGING_FRAMEWORK,
        languages=JAVA if java else KOTLIN,
        binding=_AMQP_ANN_BINDING,
        rule={
            "rule": _msg_listener_rule(
                java,
                "RabbitListener",
                "RabbitHandler",
                (
                    _msg_ann_arg(java, "^queues$", "QUEUE"),
                    _msg_ann_arg(java, "^bindings$", "QUEUE"),
                ),
            )
        },
        emit=Emit(kind="event", name="{QUEUE}", tokens=(CONSUMED_EVENT,), declaration="FN"),
        doc_key="spring_amqp.listener",
        required=("QUEUE",),
    )


def _spring_amqp_template(java: bool, with_exchange: bool) -> FrameworkModel:
    suffix = "" if java else ".kotlin"
    model_id = ("spring_amqp.template.exchange" if with_exchange else "spring_amqp.template") + suffix
    receiver = _msg_receiver(java, "RabbitTemplate|AmqpTemplate")
    if with_exchange:
        rule = _jvm_call(
            java,
            {"regex": "^convertAndSend$"},
            receiver,
            _jvm_arg(java, 1, {"pattern": "$EX"}),
            _jvm_arg(java, 2, {"pattern": "$RK"}),
            _jvm_arg(java, 3, {"regex": "."}),
        )
        emit = Emit(kind="event", name="{EX} {RK}", tokens=(PUBLISHED_EVENT,))
        required: tuple[str, ...] = ("EX", "RK")
    else:
        rule = _jvm_call(
            java,
            {"regex": "^convertAndSend$"},
            receiver,
            _jvm_arg(java, 1, {"pattern": "$RK"}),
            _jvm_arg(java, 2, {"regex": "."}),
            {"not": _jvm_arg(java, 3, {"regex": "."})},
        )
        emit = Emit(kind="event", name="{RK}", tokens=(PUBLISHED_EVENT,))
        required = ("RK",)
    return FrameworkModel(
        model_id=model_id,
        framework=MESSAGING_FRAMEWORK,
        languages=JAVA if java else KOTLIN,
        binding=_AMQP_CORE_BINDING,
        rule={"rule": rule},
        emit=emit,
        doc_key="spring_amqp.template",
        required=required,
    )


_SPRING_AUTH_ANNOTATIONS = r"^(?:[\w.]+\.)?(?:PreAuthorize|PostAuthorize|Secured|RolesAllowed)$"


def _spring_security_method(java: bool) -> FrameworkModel:
    scopes = (
        [{"kind": "method_declaration"}, {"kind": "class_declaration"}, {"kind": "interface_declaration"}]
        if java
        else [{"kind": "function_declaration"}, {"kind": "class_declaration"}]
    )
    return FrameworkModel(
        model_id="spring_security.method" if java else "spring_security.method.kotlin",
        framework=AUTH_FRAMEWORK,
        languages=JAVA if java else KOTLIN,
        binding=_SPRING_SEC_BINDING,
        rule={"rule": {"any": scopes, **_msg_annotation(java, _SPRING_AUTH_ANNOTATIONS)}},
        emit=Emit(kind="augment", augment=_AUTH_TOKENS),
        doc_key="spring_security.method",
    )


_JVM_MESSAGING: tuple[FrameworkModel, ...] = (
    _spring_kafka_listener(True),
    _spring_kafka_listener(False),
    _spring_kafka_template(True),
    _spring_kafka_template(False),
    _spring_amqp_listener(True),
    _spring_amqp_listener(False),
    _spring_amqp_template(True, False),
    _spring_amqp_template(True, True),
    _spring_amqp_template(False, False),
    _spring_amqp_template(False, True),
)
_JVM_AUTH: tuple[FrameworkModel, ...] = (
    _spring_security_method(True),
    _spring_security_method(False),
)


MODELS: tuple[FrameworkModel, ...] = (
    SPRING_MAPPING,
    SPRING_MAPPING_KOTLIN,
    SPRING_REQUEST_MAPPING,
    SPRING_REQUEST_MAPPING_KOTLIN,
    JPA_ENTITY,
    JPA_ENTITY_KOTLIN,
    JPA_ENTITY_DEFAULT,
    JPA_ENTITY_DEFAULT_KOTLIN,
    JPA_EMBEDDABLE,
    JPA_EMBEDDABLE_KOTLIN,
    SPRING_DATA_REPOSITORY,
    SPRING_DATA_REPOSITORY_KOTLIN,
    *_JVM_CLIENTS,
    *_JVM_MESSAGING,
    *_JVM_AUTH,
)

__all__ = ["DB_FRAMEWORK", "FRAMEWORK", "MAX_COLUMNS", "MODELS"]
