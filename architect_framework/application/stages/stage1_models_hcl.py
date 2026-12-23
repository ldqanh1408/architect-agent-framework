"""Infrastructure framework models on HCL (P06-80, SPEC_25 S25.53): Terraform ``resource`` and ``data`` blocks.

Each model is data for the engine in ``stage1_bindings`` running on the ``hcl`` grammar of ``ast-grep-py``.
Bound strictly to ``*.tf`` files (Terraform and OpenTofu by definition); other ``.hcl`` files (Packer, Nomad,
Terragrunt) stay unbound and retain the undecided block items of ``HclAstGrepParser`` (S25.61).
Tokens come only from the block kind (``resource`` -> ``managed_resource``, ``data`` -> ``external_dependency``),
never from resource type words. Other top-level blocks (``module``, ``provider``, ``variable``, ``output``,
``locals``, ``terraform``, ...) keep their undecided items.
"""

from __future__ import annotations

from typing import Any

from .stage1_models import Binding, Emit, FrameworkModel

FRAMEWORK = "infra"
LANGUAGES = frozenset({"hcl"})
MANAGED_RESOURCE = "managed_resource"
EXTERNAL_DEPENDENCY = "external_dependency"

_TF_BINDING = Binding(path_globs=("*.tf",))


def _top_level_two_label_block(keyword: str) -> dict[str, Any]:
    """Ast-grep Config matching a top-level HCL ``<keyword> "<TYPE>" "<NAME>" { ... }`` block."""
    return {
        "rule": {
            "kind": "block",
            "inside": {
                "kind": "body",
                "stopBy": "neighbor",
                "inside": {
                    "kind": "config_file",
                    "stopBy": "neighbor",
                },
            },
            "all": [
                {
                    "has": {
                        "kind": "string_lit",
                        "pattern": "$TYPE",
                        "stopBy": "neighbor",
                        "follows": {
                            "kind": "identifier",
                            "regex": f"^{keyword}$",
                            "stopBy": "neighbor",
                        },
                        "precedes": {
                            "kind": "string_lit",
                            "stopBy": "neighbor",
                            "precedes": {"kind": "block_start", "stopBy": "neighbor"},
                        },
                    }
                },
                {
                    "has": {
                        "kind": "string_lit",
                        "pattern": "$NAME",
                        "stopBy": "neighbor",
                        "follows": {
                            "kind": "string_lit",
                            "stopBy": "neighbor",
                            "follows": {
                                "kind": "identifier",
                                "regex": f"^{keyword}$",
                                "stopBy": "neighbor",
                            },
                        },
                        "precedes": {"kind": "block_start", "stopBy": "neighbor"},
                    }
                },
            ],
        }
    }


TERRAFORM_RESOURCE = FrameworkModel(
    model_id="terraform.resource",
    framework=FRAMEWORK,
    languages=LANGUAGES,
    binding=_TF_BINDING,
    rule=_top_level_two_label_block("resource"),
    emit=Emit(kind="resource", name="{TYPE}.{NAME}", tokens=(MANAGED_RESOURCE,)),
    derivation=("verbatim",),
    doc_key="terraform.resource",
    required=("TYPE", "NAME"),
)

TERRAFORM_DATA = FrameworkModel(
    model_id="terraform.data",
    framework=FRAMEWORK,
    languages=LANGUAGES,
    binding=_TF_BINDING,
    rule=_top_level_two_label_block("data"),
    emit=Emit(kind="data", name="{TYPE}.{NAME}", tokens=(EXTERNAL_DEPENDENCY,)),
    derivation=("verbatim",),
    doc_key="terraform.data",
    required=("TYPE", "NAME"),
)

MODELS: tuple[FrameworkModel, ...] = (
    TERRAFORM_RESOURCE,
    TERRAFORM_DATA,
)

__all__ = ["EXTERNAL_DEPENDENCY", "FRAMEWORK", "LANGUAGES", "MANAGED_RESOURCE", "MODELS"]
