"""Bound surface models (P08-22, SPEC_21 S21.2): Zustand stores, Python argparse CLIs, Airflow DAGs.

Each model is frozen data for ``stage1_bindings`` (S25.62): bound by file imports, matching AST syntax and literal
arguments only (zero heuristic word cue lists, S03.1). Official docs live in ``tests/framework_model_docs.py``.
"""

from __future__ import annotations

from typing import Any

from .stage1_models import Binding, Emit, FrameworkModel

JS_LANGUAGES = frozenset({"javascript", "typescript", "tsx"})
PY_LANGUAGES = frozenset({"python"})

CLIENT_STATE = "client_state"
TOOL_SURFACE = "tool_surface"
SOURCE_FEED = "source_feed"
DERIVED_DATASET = "derived_dataset"

_ZUSTAND_MODULES = ("zustand",)
_ARGPARSE_MODULES = ("argparse",)
_AIRFLOW_MODULES = ("airflow",)


def _module_in_program(modules: tuple[str, ...]) -> dict[str, Any]:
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


def _py_first_positional(capture: str) -> dict[str, Any]:
    return {
        "has": {
            "field": "arguments",
            "has": {"nthChild": 1, "not": {"kind": "keyword_argument"}, "pattern": f"${capture}"},
        }
    }


def _py_kwarg(name: str, capture: str) -> dict[str, Any]:
    return {
        "has": {
            "field": "arguments",
            "has": {
                "kind": "keyword_argument",
                "all": [
                    {"has": {"field": "name", "regex": f"^{name}$"}},
                    {"has": {"field": "value", "pattern": f"${capture}"}},
                ],
            },
        }
    }


ZUSTAND_STORE = FrameworkModel(
    model_id="zustand.store",
    framework="state_js",
    languages=JS_LANGUAGES,
    binding=Binding(imports=_ZUSTAND_MODULES, global_functions=("require",)),
    rule={
        "rule": {
            "kind": "variable_declarator",
            "all": [
                _module_in_program(_ZUSTAND_MODULES),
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
                {
                    "has": {
                        "field": "value",
                        "kind": "call_expression",
                        "has": {"field": "function", "regex": r"^(?:\w+\.)?(?:create|createStore)$"},
                    }
                },
            ],
        }
    },
    emit=Emit(kind="store", name="{NAME}", tokens=(CLIENT_STATE,), declaration="NAME"),
    derivation=("verbatim",),
    doc_key="zustand.store",
)

ARGPARSE_COMMAND = FrameworkModel(
    model_id="argparse.subparser",
    framework="cli_python",
    languages=PY_LANGUAGES,
    binding=Binding(imports=_ARGPARSE_MODULES),
    rule={
        "rule": {
            "kind": "call",
            "all": [
                {
                    "has": {
                        "field": "function",
                        "kind": "attribute",
                        "has": {"field": "attribute", "regex": "^add_parser$"},
                    }
                },
                {"any": [_py_first_positional("CMD"), _py_kwarg("name", "CMD")]},
            ],
        }
    },
    emit=Emit(kind="command", name="{CMD}", tokens=(TOOL_SURFACE,)),
    derivation=("verbatim",),
    doc_key="argparse.subparser",
    required=("CMD",),
)

AIRFLOW_DAG = FrameworkModel(
    model_id="airflow.dag",
    framework="data_python",
    languages=PY_LANGUAGES,
    binding=Binding(imports=_AIRFLOW_MODULES),
    rule={
        "rule": {
            "kind": "call",
            "all": [
                {
                    "has": {
                        "field": "function",
                        "any": [
                            {"kind": "identifier", "regex": "^DAG$"},
                            {"kind": "attribute", "has": {"field": "attribute", "regex": "^DAG$"}},
                        ],
                    }
                },
                {"any": [_py_first_positional("ID"), _py_kwarg("dag_id", "ID")]},
            ],
        }
    },
    emit=Emit(kind="pipeline", name="{ID}", tokens=(SOURCE_FEED, DERIVED_DATASET)),
    derivation=("verbatim",),
    doc_key="airflow.dag",
    required=("ID",),
)

MODELS: tuple[FrameworkModel, ...] = (ZUSTAND_STORE, ARGPARSE_COMMAND, AIRFLOW_DAG)

__all__ = [
    "AIRFLOW_DAG",
    "ARGPARSE_COMMAND",
    "CLIENT_STATE",
    "DERIVED_DATASET",
    "MODELS",
    "SOURCE_FEED",
    "TOOL_SURFACE",
    "ZUSTAND_STORE",
]
