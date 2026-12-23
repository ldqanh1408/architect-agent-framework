"""Manifest, build-file, and IaC fact readers split from ``stage0_facts`` to keep modules under 500 lines."""

from __future__ import annotations

import json
import re
import tomllib
from typing import Any, Iterable, Mapping

from architect_framework.application.stages import stage1_astgrep as astgrep
from architect_framework.application.stages.stage1_parsers_dockerfile import dockerfile_facts

# The dependency configurations of the Gradle Java plugin, read in both `build.gradle` and `build.gradle.kts`.
_GRADLE_CONFIGURATIONS = (
    "implementation",
    "api",
    "compileOnly",
    "runtimeOnly",
    "testImplementation",
    "testCompileOnly",
    "testRuntimeOnly",
    "annotationProcessor",
)
# Groovy has no grammar in ast-grep-py, so `build.gradle` keeps a regex reader (SPEC_25 CF-00 §4): comments are cut
# (a quoted string is kept whole), then a configuration is read in string or map notation.
_GROOVY_COMMENT = re.compile(r"""('(?:[^'\\\n]|\\.)*'|"(?:[^"\\\n]|\\.)*")|//[^\n]*|/\*.*?\*/""", re.S)
_GROOVY_DEPENDENCY = re.compile(
    rf"""\b(?:{"|".join(_GRADLE_CONFIGURATIONS)})\b\s*\(?\s*"""
    r"""(?:["']([^"'\n]+)["']|group\s*:\s*["']([^"'\n]+)["']\s*,\s*name\s*:\s*["']([^"'\n]+)["'])"""
)

# ast-grep rules, as data, for the readers of Kotlin Gradle scripts, Gemfiles and Terraform (SPEC_25 S25.21): a rule
# matches only code, so a comment, a heredoc or an interpolated string yields nothing.
_KTS_DEPENDENCY_RULE = {
    "rule": {
        "kind": "string_literal",
        "inside": {
            "kind": "value_argument",
            "nthChild": 1,
            "not": {"has": {"kind": "simple_identifier"}},
            "inside": {
                "kind": "value_arguments",
                "inside": {
                    "kind": "call_suffix",
                    "inside": {
                        "kind": "call_expression",
                        "has": {"kind": "simple_identifier", "regex": f"^({'|'.join(_GRADLE_CONFIGURATIONS)})$"},
                    },
                },
            },
        },
    }
}
_GEM_RULE = {
    "rule": {
        "kind": "string",
        "nthChild": 1,
        "inside": {
            "kind": "argument_list",
            "inside": {
                "kind": "call",
                "not": {"has": {"field": "receiver", "regex": "."}},
                "has": {"field": "method", "kind": "identifier", "regex": "^gem$"},
            },
        },
    }
}
TERRAFORM_BLOCK_RULE = {
    "rule": {
        "kind": "block",
        "inside": {"kind": "body", "inside": {"kind": "config_file"}},
        "has": {"kind": "identifier", "regex": "^(resource|provider|module)$"},
    }
}
_LITERAL_PARTS = frozenset({"string_content", "template_literal"})
_QUOTES = frozenset({"quoted_template_start", "quoted_template_end"})
_CARGO_TABLES = ("dependencies", "dev-dependencies", "build-dependencies")


def _coordinate(notation: str) -> str:
    parts = notation.split(":")
    return ".".join(parts[:2]).lower() if len(parts) > 1 else parts[0].lower()


def literal_text(node: Any, *, prefix: bool = False) -> str:
    """The text of a string literal node; an interpolated one gives ``""``, or with ``prefix`` its literal text up to
    the first interpolation."""
    text = ""
    for part in (c for c in node.children() if c.is_named() and c.kind() not in _QUOTES):
        if part.kind() not in _LITERAL_PARTS:
            return text if prefix else ""
        text += part.text()
    return text


def match_syntax(syntax: str, text: str, rule: dict[str, Any]) -> list[Any]:
    return astgrep.match_rules(astgrep.parse_source(syntax, text), rule)


def parse_gradle(text: str) -> Iterable[tuple[str, str]]:
    code = _GROOVY_COMMENT.sub(lambda m: m.group(1) or "", text)
    for match in _GROOVY_DEPENDENCY.finditer(code):
        notation, group, name = match.groups()
        yield "dependency", _coordinate(notation) if notation else f"{group}.{name}".lower()


def parse_gradle_kts(text: str) -> Iterable[tuple[str, str]]:
    for node in match_syntax("kotlin", text, _KTS_DEPENDENCY_RULE):
        # "group:artifact:$version" names its module literally; only the version, which is not read, is interpolated.
        head = literal_text(node, prefix=True)
        notation = literal_text(node) or (head if head.count(":") >= 2 else "")
        if notation:
            yield "dependency", _coordinate(notation)


def parse_gradle_catalog(text: str) -> Iterable[tuple[str, str]]:
    for entry in (tomllib.loads(text).get("libraries") or {}).values():
        if isinstance(entry, str):
            module = entry
        elif isinstance(entry, Mapping):
            module = entry.get("module") or f"{entry.get('group', '')}:{entry.get('name', '')}"
        else:
            continue
        group, _, name = str(module).partition(":")
        if group and name:
            yield "dependency", f"{group}.{name.split(':', 1)[0]}".lower()


def parse_go_mod(text: str) -> Iterable[tuple[str, str]]:
    """The modules a ``go.mod`` requires directly, by its line grammar (go.dev/ref/mod; no Python library reads it):
    ``require path version`` and the lines of a ``require ( ... )`` block, without a requirement marked
    ``// indirect``. Every other directive and block (``replace``, ``exclude``, ``retract``, ``tool``) is skipped."""
    block = ""
    for raw in text.splitlines():
        code, _, comment = raw.partition("//")
        indirect = comment.strip().split(";", 1)[0].strip() == "indirect"
        words = code.replace("(", " ( ").replace(")", " ) ").split()
        if not words:
            continue
        if block:
            if words == [")"]:
                block = ""
            elif block == "require" and not indirect:
                yield "dependency", words[0].strip('"`').lower()
        elif words[1:] == ["("]:
            block = words[0]
        elif words[0] == "require" and len(words) >= 3 and not indirect:
            yield "dependency", words[1].strip('"`').lower()


def parse_cargo(text: str) -> Iterable[tuple[str, str]]:
    data = tomllib.loads(text)
    tables = [data.get(t) for t in _CARGO_TABLES]
    tables.extend(target.get(t) for target in (data.get("target") or {}).values() for t in _CARGO_TABLES)
    tables.append((data.get("workspace") or {}).get("dependencies"))
    for table in tables:
        for key, entry in (table or {}).items():
            renamed = entry.get("package") if isinstance(entry, Mapping) else None
            yield "dependency", str(renamed or key).lower()


def parse_composer(text: str) -> Iterable[tuple[str, str]]:
    data = json.loads(text)
    for key in ("require", "require-dev"):
        for name in data.get(key) or {}:
            # A platform package (php, ext-*, lib-*, composer-plugin-api) has no vendor, so no "/".
            if "/" in name:
                yield "dependency", name.strip().lower()


def parse_gemfile(text: str) -> Iterable[tuple[str, str]]:
    for node in match_syntax("ruby", text, _GEM_RULE):
        name = literal_text(node)
        if name:
            yield "dependency", name.lower()


def parse_dockerfile(text: str) -> Iterable[tuple[str, str]]:
    return dockerfile_facts(text)


__all__ = [
    "TERRAFORM_BLOCK_RULE",
    "literal_text",
    "match_syntax",
    "parse_cargo",
    "parse_composer",
    "parse_dockerfile",
    "parse_gemfile",
    "parse_go_mod",
    "parse_gradle",
    "parse_gradle_catalog",
    "parse_gradle_kts",
]
