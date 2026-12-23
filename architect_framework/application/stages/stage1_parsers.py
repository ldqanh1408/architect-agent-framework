"""Stage 1 parser registry for documents and code.

CodeGraph reads D-LANG and Vue/Svelte/Astro through ``CodeIndexPort``. The ast-grep layer checks syntax regions and
reads language-defined members. Markdown, SQL DDL, schema documents, HCL, Mermaid and PlantUML use format parsers.

Framework models (S25.62) are data: each family ``stage1_models_<family>`` (CF-63..70) adds its ``MODELS`` to
``FRAMEWORK_MODELS``, and a code file is then read with the models of its syntax applied (``stage1_bindings``).
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import PurePosixPath
from typing import Sequence

from architect_framework.application.ports import CODE_INDEX_LANGUAGE_BY_SUFFIX, CodeFile, CodeIndexResult, code_index_path

from . import stage1_astgrep as astgrep
from .stage1_bindings import FrameworkModelParser, _HTML_SUFFIXES, framework_items
from .stage1_code_index import CodeIndexParser
from .stage1_models import FrameworkModel
from .stage1_parsers_base import ParsedItem, Stage1Parser, error_item, make_item
from .stage1_parsers_diagram import DiagramParser
from .stage1_parsers_dockerfile import DockerfileParser
from .stage1_parsers_proto import ProtoParser
from .stage1_parsers_graphql import GraphQLParser
from .stage1_parsers_md import MarkdownParser
from .stage1_parsers_schema import SchemaDocumentParser
from .stage1_parsers_sql import SqlDdlParser
from .stage1_structure_hcl import HclAstGrepParser


def _html_models() -> tuple[FrameworkModel, ...]:
    from .stage1_models_html import MODELS as html_models  # noqa: PLC0415

    return html_models


def _hcl_models() -> tuple[FrameworkModel, ...]:
    from .stage1_models_hcl import MODELS as hcl_models  # noqa: PLC0415

    return hcl_models


def _framework_models() -> tuple[FrameworkModel, ...]:
    from .stage1_models_dotnet import MODELS as dotnet_models  # noqa: PLC0415
    from .stage1_models_go import MODELS as go_models  # noqa: PLC0415
    from .stage1_models_hcl import MODELS as hcl_models  # noqa: PLC0415
    from .stage1_models_html import MODELS as html_models  # noqa: PLC0415
    from .stage1_models_js import MODELS as js_models  # noqa: PLC0415
    from .stage1_models_jvm import MODELS as jvm_models  # noqa: PLC0415
    from .stage1_models_php import MODELS as php_models  # noqa: PLC0415
    from .stage1_models_python import MODELS as python_models  # noqa: PLC0415
    from .stage1_models_ruby import MODELS as ruby_models  # noqa: PLC0415
    from .stage1_models_rust import MODELS as rust_models  # noqa: PLC0415
    from .stage1_models_surfaces import MODELS as surface_models  # noqa: PLC0415
    from .stage1_models_swift import MODELS as swift_models  # noqa: PLC0415

    return (
        *js_models,
        *python_models,
        *jvm_models,
        *dotnet_models,
        *go_models,
        *rust_models,
        *php_models,
        *ruby_models,
        *swift_models,
        *html_models,
        *hcl_models,
        *surface_models,
    )


# Syntax tags: a file extension or a code-fence language names the syntax, not a meaning.
_SYNTAX_BY_NAME = {
    "dockerfile": "dockerfile",
    "containerfile": "dockerfile",
}
_SYNTAX_BY_SUFFIX = {
    ".md": "markdown",
    ".markdown": "markdown",
    ".txt": "markdown",
    ".rst": "markdown",
    ".sql": "sql",
    ".ddl": "sql",
    ".tf": "hcl",
    ".hcl": "hcl",
    ".tfvars": "hcl",
    ".graphql": "graphql",
    ".graphqls": "graphql",
    ".gql": "graphql",
    ".dockerfile": "dockerfile",
    ".proto": "proto",
    ".avsc": "schema",
    ".json": "schema",
    ".yml": "schema",
    ".yaml": "schema",
    ".mmd": "mermaid",
    ".mermaid": "mermaid",
    ".puml": "plantuml",
    ".plantuml": "plantuml",
    ".iuml": "plantuml",
}
# Every other code suffix the code index reads has no parser of its own (S25.60).
_SYNTAX_BY_SUFFIX.update({s: "code_index" for s in CODE_INDEX_LANGUAGE_BY_SUFFIX if s not in _SYNTAX_BY_SUFFIX})
# HTML and template suffixes (S25.69): read by HtmlModelParser via ast-grep Html grammar; .razor/.cshtml stay unparsed.
_SYNTAX_BY_SUFFIX.update({s: "html" for s in sorted(_HTML_SUFFIXES) if s not in _SYNTAX_BY_SUFFIX})
_SYNTAX_BY_FENCE = {
    "markdown": "markdown",
    "md": "markdown",
    "sql": "sql",
    "postgresql": "sql",
    "pgsql": "sql",
    "plpgsql": "sql",
    "mysql": "sql",
    "sqlite": "sql",
    "tsql": "sql",
    "mssql": "sql",
    "python": "python",
    "py": "python",
    "ts": "typescript",
    "typescript": "typescript",
    "tsx": "tsx",
    "js": "javascript",
    "javascript": "javascript",
    "jsx": "jsx",
    "hcl": "hcl",
    "terraform": "hcl",
    "tf": "hcl",
    "dockerfile": "dockerfile",
    "docker": "dockerfile",
    "proto": "proto",
    "protobuf": "proto",
    "graphql": "graphql",
    "json": "schema",
    "yaml": "schema",
    "yml": "schema",
    "mermaid": "mermaid",
    "plantuml": "plantuml",
    "puml": "plantuml",
}


_FENCE_SUFFIXES = {"python": ".py", "typescript": ".ts", "tsx": ".tsx", "javascript": ".js", "jsx": ".jsx"}


class CodeFenceParser:
    """Index a fenced snippet using its language and retain the document coordinates."""

    def __init__(self, suffix: str) -> None:
        self.index_path = "fence" + suffix
        self.code = CodeIndexParser()

    def parse(self, file: str, text: str, line_offset: int = 0) -> list[ParsedItem]:
        items = self.code.parse(self.index_path, text, line_offset)
        failure = next((item for item in items if item.kind == "parse_error"), None)
        if failure is not None:
            return [error_item(file, text.split("\n"), failure.undecided_reason, line_offset)]
        return [
            replace(item, file=file, name=file if item.name == self.index_path else item.name)
            for item in items
        ]


class HtmlModelParser:
    """HTML and template parser using ast-grep ``html`` models (S25.69); ignores template syntax errors."""

    def __init__(self, models: Sequence[FrameworkModel] | None = None) -> None:
        active = _html_models() if models is None else models
        self.models = tuple(m for m in active if "html" in m.languages)

    def parse(self, file: str, text: str, line_offset: int = 0) -> list[ParsedItem]:
        lines = text.split("\n")
        if not astgrep.ASTGREP_AVAILABLE:
            reason = f"HTML/template not read: {astgrep.ASTGREP_ERROR}"
            return [make_item(file, lines, 1, len(lines), "unparsed", file, undecided=reason, offset=line_offset)]
        path = code_index_path(file)
        if path is None or not self.models:
            return []
        result = CodeIndexResult(available=True, files=(CodeFile(path, "html", 0, ""),))
        return [m.item for m in framework_items(result, file, text, self.models, line_offset)]


class HclModelParser(HclAstGrepParser):
    """HCL parser with ``hcl`` framework models applied; standalone ``HclAstGrepParser`` stays undecided."""

    def __init__(
        self,
        base: HclAstGrepParser,
        models: Sequence[FrameworkModel] | None = None,
        result: CodeIndexResult | None = None,
    ) -> None:
        active = _hcl_models() if models is None else models
        self._wrapped = FrameworkModelParser(base, tuple(m for m in active if "hcl" in m.languages), result)

    def parse(self, file: str, text: str, line_offset: int = 0) -> list[ParsedItem]:
        return self._wrapped.parse(file, text, line_offset)


class ParserRegistry:
    """Resolves a path or a fence language to the parser of that syntax, or ``None``.

    ``code_index_result`` is the run's index. A caller without a workspace index gets a single-file index. Code
    fences are indexed as snippets and keep coordinates in their document. Framework models apply to code files.
    """

    def __init__(self, code_index_result: CodeIndexResult | None = None, models: Sequence[FrameworkModel] | None = None) -> None:
        active_models = _framework_models() if models is None else models
        code_index = CodeIndexParser(code_index_result)
        hcl = HclAstGrepParser()
        hcl_models = tuple(m for m in active_models if "hcl" in m.languages)
        self._parsers: dict[str, Stage1Parser] = {
            "sql": SqlDdlParser(),
            **{syntax: CodeFenceParser(suffix) for syntax, suffix in _FENCE_SUFFIXES.items()},
            "hcl": hcl,
            "schema": SchemaDocumentParser(),
            "graphql": GraphQLParser(),
            "dockerfile": DockerfileParser(),
            "proto": ProtoParser(),
            "mermaid": DiagramParser("mermaid"),
            "plantuml": DiagramParser("plantuml"),
        }
        self._parsers["markdown"] = MarkdownParser(self.for_fence)
        self._by_path: dict[str, Stage1Parser] = {
            **self._parsers,
            "code_index": FrameworkModelParser(code_index, active_models, code_index_result) if active_models else code_index,
            "hcl": HclModelParser(hcl, hcl_models, code_index_result) if hcl_models else hcl,
            "html": HtmlModelParser(active_models),
        }

    def for_path(self, path: str) -> Stage1Parser | None:
        pure = PurePosixPath(path.replace("\\", "/"))
        name = pure.name.lower()
        syntax = _SYNTAX_BY_NAME.get(name)
        if syntax is None and (name.startswith("dockerfile.") or name.startswith("containerfile.")):
            syntax = "dockerfile"
        if syntax is None:
            syntax = _SYNTAX_BY_SUFFIX.get(pure.suffix.lower(), "")
        return self._by_path.get(syntax)

    def for_fence(self, lang: str) -> Stage1Parser | None:
        return self._parsers.get(_SYNTAX_BY_FENCE.get(lang.lower(), ""))


def default_registry() -> ParserRegistry:
    return ParserRegistry()


def __getattr__(name: str) -> object:
    if name == "FRAMEWORK_MODELS":
        return _framework_models()
    if name == "HTML_MODELS":
        return _html_models()
    if name == "HCL_MODELS":
        return _hcl_models()
    if name == "HTML_SUFFIXES":
        from .stage1_models_html import HTML_SUFFIXES  # noqa: PLC0415

        return HTML_SUFFIXES
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = ["ParsedItem", "ParserRegistry", "Stage1Parser", "default_registry", "error_item", "make_item"]
