"""Foundation URLSession and same-file URLRequest declarations (S25.68)."""

from __future__ import annotations

from typing import Any

from .stage1_models import Binding, Emit, FrameworkModel
from .stage1_parsers_base import OUTBOUND_CALL


def _arg(label: str, value: dict[str, Any]) -> dict[str, Any]:
    return {
        "has": {
            "kind": "call_suffix",
            "has": {
                "kind": "value_arguments",
                "has": {
                    "kind": "value_argument",
                    "nthChild": 1,
                    "all": [
                        {"has": {"kind": "value_argument_label", "regex": f"^{label}$"}},
                        {"has": {"nthChild": 2, **value}},
                    ],
                },
            },
        }
    }


def _call(name: str, *args: dict[str, Any]) -> dict[str, Any]:
    return {"kind": "call_expression", "all": [{"has": {"nthChild": 1, "regex": name}}, *args]}


_URL_CALL = _call(r"^(?:Foundation\.)?URL$", _arg("string", {"pattern": "$URL"}))
_URL = {"any": [_URL_CALL, {"kind": "postfix_expression", "has": _URL_CALL}]}
_REQUEST = _call(r"^(?:Foundation\.)?URLRequest$", _arg("url", _URL))


def _same_file_property(name: str, value: dict[str, Any]) -> dict[str, Any]:
    return {
        "inside": {
            "stopBy": "end",
            "kind": "source_file",
            "has": {
                "stopBy": "end",
                "kind": "property_declaration",
                "all": [
                    {"has": {"kind": "pattern", "has": {"kind": "simple_identifier", "pattern": f"${name}"}}},
                    {"has": value},
                ],
            },
        }
    }


_REQUEST_METHOD = {
    "inside": {
        "stopBy": "end",
        "kind": "source_file",
        "has": {
            "stopBy": "end",
            "kind": "assignment",
            "all": [
                {
                    "has": {
                        "kind": "directly_assignable_expression",
                        "has": {
                            "kind": "navigation_expression",
                            "all": [
                                {"has": {"nthChild": 1, "pattern": "$REQUEST"}},
                                {"has": {"kind": "navigation_suffix", "regex": r"^\.httpMethod$"}},
                            ],
                        },
                    }
                },
                {"has": {"nthChild": 2, "pattern": "$METHOD"}},
            ],
        },
    }
}


def _destination(label: str) -> dict[str, Any]:
    return {
        "any": [
            _arg(label, _URL),
            _arg(label, _REQUEST),
            {"all": [_arg(label, {"kind": "simple_identifier", "pattern": "$REF"}), _same_file_property("REF", _URL)]},
            {
                "all": [
                    _arg(label, {"kind": "simple_identifier", "pattern": "$REQUEST"}),
                    _same_file_property("REQUEST", _REQUEST),
                    {"any": [_REQUEST_METHOD, {"kind": "call_expression"}]},
                ]
            },
            _arg(label, {"pattern": "$URL"}),
        ]
    }


URL_SESSION = FrameworkModel(
    model_id="swift.urlsession",
    framework="client",
    languages=frozenset({"swift"}),
    binding=Binding(imports=("Foundation", "FoundationNetworking")),
    rule={
        "rule": _call(
            r"^(?:Foundation\.)?URLSession\.shared\.(?:dataTask|data|downloadTask|download|uploadTask|upload)$",
            {"any": [_destination("with"), _destination("from"), _destination("for")]},
        )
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
    derivation=("template_path", "verb_table", "documented_default"),
    verb_table={verb: verb for verb in ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS")},
    defaults={"METHOD": "GET"},
    doc_key="swift.urlsession",
)

MODELS = (URL_SESSION,)
