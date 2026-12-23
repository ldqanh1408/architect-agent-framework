"""HTML, template and SFC file-route models (P06-73, SPEC_25 S25.69): SvelteKit, Astro, htmx.

Each model is data for the engine in ``stage1_bindings`` running on the ``html`` grammar of ``ast-grep-py``.
Blazor ``.razor`` and Razor Pages ``.cshtml`` are intentionally excluded and stay ``unparsed`` in 1.0.0.
Template syntax errors in ``.j2``/``.erb``/... are ignored so htmx attributes are read without emitting ``parse_error``.
"""

from __future__ import annotations

from .stage1_models import Binding, Emit, FrameworkModel
from .stage1_parsers_base import OUTBOUND_CALL

FRAMEWORK = "views"
LANGUAGES = frozenset({"html"})
USER_FACING_VIEW = "user_facing_view"
BACKEND_CALL = "backend_call"

HTML_SUFFIXES: tuple[str, ...] = (
    ".html",
    ".htm",
    ".erb",
    ".ejs",
    ".j2",
    ".jinja",
    ".jinja2",
    ".twig",
    ".hbs",
    ".handlebars",
    ".mustache",
)

HTMX_VERBS: dict[str, str] = {
    "hx-get": "GET",
    "data-hx-get": "GET",
    "hx-post": "POST",
    "data-hx-post": "POST",
    "hx-put": "PUT",
    "data-hx-put": "PUT",
    "hx-patch": "PATCH",
    "data-hx-patch": "PATCH",
    "hx-delete": "DELETE",
    "data-hx-delete": "DELETE",
}

SVELTEKIT_PAGE = FrameworkModel(
    model_id="sveltekit.page",
    framework=FRAMEWORK,
    languages=LANGUAGES,
    binding=Binding(
        path_globs=(
            "src/routes/+page.svelte",
            "*/src/routes/+page.svelte",
            "src/routes/*/+page.svelte",
            "*/src/routes/*/+page.svelte",
        )
    ),
    rule={"rule": {"kind": "document"}},
    emit=Emit(kind="view", name="{path}", tokens=(USER_FACING_VIEW,)),
    derivation=("file_route",),
    doc_key="sveltekit.page",
    file_root="sveltekit/routes",
)

ASTRO_PAGE = FrameworkModel(
    model_id="astro.page",
    framework=FRAMEWORK,
    languages=LANGUAGES,
    binding=Binding(
        path_globs=(
            "src/pages/*.astro",
            "*/src/pages/*.astro",
            "src/pages/*.html",
            "*/src/pages/*.html",
        )
    ),
    rule={"rule": {"kind": "document"}},
    emit=Emit(kind="view", name="{path}", tokens=(USER_FACING_VIEW,)),
    derivation=("file_route",),
    doc_key="astro.page",
    file_root="astro/pages",
)

HTMX_ATTRIBUTE = FrameworkModel(
    model_id="htmx.attribute",
    framework=FRAMEWORK,
    languages=LANGUAGES,
    binding=Binding(path_globs=tuple(f"*{ext}" for ext in HTML_SUFFIXES)),
    rule={
        "rule": {
            "kind": "attribute",
            "all": [
                {
                    "has": {
                        "kind": "attribute_name",
                        "pattern": "$ATTR",
                        "regex": r"^(?:data-)?hx-(?:get|post|put|patch|delete)$",
                    }
                },
                {
                    "has": {
                        "any": [
                            {"kind": "quoted_attribute_value", "has": {"kind": "attribute_value", "pattern": "$URL"}},
                            {"kind": "attribute_value", "pattern": "$URL"},
                        ]
                    }
                },
            ],
        }
    },
    emit=Emit(
        kind="call",
        name="{verb} {path}",
        path="URL",
        verb_capture="ATTR",
        url=True,
        absolute_tokens=(OUTBOUND_CALL,),
        relative_tokens=(BACKEND_CALL,),
    ),
    derivation=("verb_table",),
    doc_key="htmx.attribute",
    required=("URL",),
    verb_table=HTMX_VERBS,
)

MODELS: tuple[FrameworkModel, ...] = (
    SVELTEKIT_PAGE,
    ASTRO_PAGE,
    HTMX_ATTRIBUTE,
)

__all__ = ["FRAMEWORK", "HTML_SUFFIXES", "LANGUAGES", "MODELS"]
