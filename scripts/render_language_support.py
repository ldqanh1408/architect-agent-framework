"""Render and drift-check the README language & framework support section.

The rendered section lives between ``<!-- aaf:language-support:start -->`` and
``<!-- aaf:language-support:end -->`` in ``README.md``, placed immediately before the
safe-upgrade heading. Everything outside the two markers is untouched.

Reading levels are derived dynamically from ``contracts/dp/DP-01.yml``, the Stage 1
parser registry (``_SYNTAX_BY_SUFFIX`` and ``CODE_INDEX_LANGUAGE_BY_SUFFIX``),
``FRAMEWORK_MODELS`` and ``requirements.lock.txt`` — never declared manually.

Usage:
    python scripts/render_language_support.py --write [--readme <path>]
    python scripts/render_language_support.py --check [--readme <path>]
"""

from __future__ import annotations

import argparse
import difflib
import re
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from architect_framework.application.ports import CODE_INDEX_LANGUAGE_BY_SUFFIX  # noqa: E402
from architect_framework.application.stages.stage1_models import FrameworkModel  # noqa: E402
from architect_framework.application.stages.stage1_parsers import (  # noqa: E402
    FRAMEWORK_MODELS,
    _SYNTAX_BY_SUFFIX,
)
from architect_framework.infrastructure.code_index.codegraph_adapter import (  # noqa: E402
    EXPECTED_VERSION as CODEGRAPH_EXPECTED_VERSION,
)

START_MARKER = "<!-- aaf:language-support:start -->"
END_MARKER = "<!-- aaf:language-support:end -->"
ANCHOR_HEADING = "## Safe Upgrades & Data Preservation"

LEVEL_FRAMEWORK = "framework"
LEVEL_STRUCTURE = "structure"
LEVEL_FORMAT = "format"
LEVEL_MANIFEST = "manifest"
LEVEL_BELOW_CUT = "below_cut"

_LOCK_LINE_RE = re.compile(r"^\s*([A-Za-z0-9_.-]+)==([^\s\\;]+)")

_LANGUAGE_LABELS: Mapping[str, str] = {
    "c": "C",
    "cpp": "C++",
    "csharp": "C#",
    "dart": "Dart",
    "elixir": "Elixir",
    "go": "Go",
    "java": "Java",
    "javascript": "JavaScript",
    "kotlin": "Kotlin",
    "lua": "Lua",
    "nix": "Nix",
    "php": "PHP",
    "python": "Python",
    "r": "R",
    "ruby": "Ruby",
    "rust": "Rust",
    "scala": "Scala",
    "swift": "Swift",
    "typescript": "TypeScript",
}

# Survey share notes for known below-cut source languages (documentation only).
_BELOW_CUT_LANGUAGE_NOTES: Mapping[str, str] = {
    "dart": "4.9% in Stack Overflow 2026 (< 5%)",
    "r": "4.5% in Stack Overflow 2026 (< 5%)",
    "nix": "4.4% in Stack Overflow 2026 (< 5%)",
    "elixir": "2.6% in Stack Overflow 2026 (< 5%)",
    "scala": "2.2% in Stack Overflow 2026 (< 5%)",
}

_TOKEN_CATEGORY: Mapping[str, str] = {
    "inbound_port": "endpoint",
    "persistence_requirement": "table/entity",
    "domain_entity": "table/entity",
    "lifecycle_state": "table/entity",
    "outbound_call": "client",
    "backend_call": "client",
    "published_event": "message",
    "consumed_event": "message",
    "access_control": "auth",
    "authorization_rule": "auth",
    "authentication_rule": "auth",
    "authorization_policy": "auth",
    "user_facing_view": "view",
    "client_state": "view",
    "deployable_unit": "infra",
    "managed_resource": "infra",
    "external_dependency": "infra",
    "kubernetes": "infra",
    "schema_migration": "table/entity",
    "sql_schema": "table/entity",
    "grpc_proto": "endpoint",
    "graphql_schema": "endpoint",
    "webhook_adapter": "endpoint",
    "asyncapi": "message",
    "c4_context": "diagram",
    "c4_component": "diagram",
    "deployment_diagram": "diagram",
    "sequence_diagram": "diagram",
    "state_diagram": "diagram",
    "state_machine": "diagram",
    "dataflow_diagram": "diagram",
}

_CATEGORY_ORDER: tuple[str, ...] = (
    "endpoint",
    "table/entity",
    "client",
    "message",
    "auth",
    "view",
    "infra",
)


@dataclass(frozen=True)
class BelowCutFramework:
    """A framework intentionally excluded from 1.0.0 models under survey cut rules."""

    name: str
    survey: str
    cut_rule: str


@dataclass(frozen=True)
class Limitation:
    """A known 1.0.0 reading limitation pinned to a collectable pytest node ID."""

    description: str
    scope: str
    test_node_id: str


@dataclass(frozen=True)
class KeptReader:
    """A user-visible hand-written reader kept intentionally in 1.0.0."""

    format_name: str
    module: str
    symbol: str
    reason: str


# Documentation data: lives in scripts/, never inside architect_framework/.
BELOW_CUT_FRAMEWORKS: tuple[BelowCutFramework, ...] = (
    BelowCutFramework("Nuxt", "4.4% (SO 2026)", "Rule F1 (< 5% in SO 2026)"),
    BelowCutFramework("Deno", "4.0% (SO 2026)", "Rule F1 (< 5% in SO 2026)"),
    BelowCutFramework("Symfony", "4.0% (SO 2026)", "Rule F1 (< 5% in SO 2026)"),
    BelowCutFramework("Fastify", "3.5% (SO 2026)", "Rule F1 (< 5% in SO 2026)"),
    BelowCutFramework("Hono", "2.8% (SO 2026)", "Rule F1 (< 5% in SO 2026)"),
    BelowCutFramework("Koa", "0.9% (SO 2026)", "Rule F1 (< 5% in SO 2026)"),
    BelowCutFramework("Remix", "< 5% (SO 2026)", "Rule F1 (< 5% in SO 2026)"),
    BelowCutFramework("Drupal", "< 5% (SO 2026)", "Rule F1 (< 5% in SO 2026)"),
    BelowCutFramework(
        "Actix Web",
        "< 3.6% (SO 2026)",
        "Rule F2 (Rust selects the top SO 2026 entry: Axum at 3.6%)",
    ),
    BelowCutFramework(
        "Rocket",
        "< 3.6% (SO 2026)",
        "Rule F2 (Rust selects the top SO 2026 entry: Axum at 3.6%)",
    ),
    BelowCutFramework("Quarkus", "0.3% (SO 2026)", "Rule F1 (< 5% in SO 2026)"),
    BelowCutFramework(
        "Phoenix",
        "Elixir 2.6% (SO 2026)",
        "Host language is below the 5% SO 2026 cut",
    ),
    BelowCutFramework(
        "Django REST Framework",
        "not split as a separate >= 5% entry (SO 2026)",
        "Rule F1 (core Django is modeled at 11.3%)",
    ),
    BelowCutFramework("Ktor", "< 5% (SO 2026)", "Rule F1 (< 5% in SO 2026)"),
    BelowCutFramework("SolidJS", "< 5% (SO 2026)", "Rule F1 (< 5% in SO 2026)"),
)

LIMITATIONS: tuple[Limitation, ...] = (
    Limitation(
        description=(
            "`codegraph` 1.6.5 is an external prerequisite (`AAF_CODEGRAPH_BIN`, `codegraph_bin`, or `PATH`); "
            "if the binary is missing or has a different version, harvested code files stay `unparsed`."
        ),
        scope="CodeGraph",
        test_node_id=(
            "tests/test_codegraph_adapter.py::FailClosedTests"
            "::test_a_missing_binary_leaves_harvested_code_files_unparsed"
        ),
    ),
    Limitation(
        description=(
            "`ast-grep-py` publishes wheels for Windows x64/x86, Linux glibc x64/arm64, and macOS x64/arm64; "
            "Alpine (musl) and Windows ARM64 are not supported yet (missing package fails closed as `unparsed`)."
        ),
        scope="ast-grep-py",
        test_node_id=(
            "tests/test_stage1_astgrep.py::FailClosedTests"
            "::test_without_ast_grep_hcl_is_unparsed_and_doctor_says_so"
        ),
    ),
    Limitation(
        description=(
            "Blazor (`.razor`) and Razor Pages (`.cshtml`) are not parsed in 1.0.0 due to lack of a full Razor "
            "grammar separating `@page`/`@inject`/`@code`; files stay `unparsed`."
        ),
        scope="Razor / Blazor",
        test_node_id=(
            "tests/test_codegraph_adapter.py::RegistryTests"
            "::test_the_fourteen_languages_and_three_hosts_have_the_code_index_parser"
        ),
    ),
    Limitation(
        description=(
            "Only literal names and paths (or same-file immutable string constants) are resolved; "
            "routes or URLs assembled from variables or dynamic expressions stay `undecided`."
        ),
        scope="Route literals",
        test_node_id=(
            "tests/test_stage1_framework_models.py::FrameworkModelHarnessTests"
            "::test_case04_non_literal_argument_is_undecided_with_a_reason"
        ),
    ),
    Limitation(
        description=(
            "Route prefixes attached from another file (mount, include, global prefix) are not stitched across files; "
            "only same-file prefixes are joined."
        ),
        scope="Route prefixes",
        test_node_id=(
            "tests/test_stage1_framework_models.py::FrameworkModelHarnessTests"
            "::test_case07_same_file_prefixes_join_with_exactly_one_slash"
        ),
    ),
    Limitation(
        description="`.h` header files are always parsed as C syntax (never heuristically guessed as C++ from content).",
        scope="C headers",
        test_node_id=(
            "tests/test_stage1_astgrep.py::ErrorGuardTests"
            "::test_php_with_inline_html_and_c_headers_with_cpp_are_not_false_errors"
        ),
    ),
    Limitation(
        description=(
            "A syntax error in a GraphQL document yields one `parse_error` for the file because `graphql-core` "
            "stops on the first error (no partial recovery); JS/TS `gql` tagged templates are not parsed yet."
        ),
        scope="GraphQL",
        test_node_id=(
            "tests/test_stage1_parsers_corpus.py::ParserCorpusTests"
            "::test_malformed_corpus_files_yield_parse_error_without_crash"
        ),
    ),
    Limitation(
        description="External `$ref` pointers in OpenAPI/JSON Schema are not dereferenced and stay `undecided`.",
        scope="OpenAPI / JSON Schema",
        test_node_id=(
            "tests/test_stage1_parsers_corpus.py::ParserCorpusTests"
            "::test_every_corpus_file_matches_expected_units_and_anchors"
        ),
    ),
    Limitation(
        description=(
            "Only core Kubernetes workloads (`apps/v1` Deployment/StatefulSet/DaemonSet/ReplicaSet, "
            "`batch/v1` Job/CronJob, `v1` Pod) emit `deployable_unit`; CRDs and other kinds carry an `undecided` reason."
        ),
        scope="Kubernetes",
        test_node_id=(
            "tests/test_stage1_parsers_corpus.py::ParserCorpusTests"
            "::test_every_corpus_file_matches_expected_units_and_anchors"
        ),
    ),
    Limitation(
        description="`go.mod`: `replace` and `exclude` directives are ignored; lines marked `// indirect` are not treated as direct dependencies.",
        scope="Go manifests",
        test_node_id=(
            "tests/test_stage0_facts_and_selection.py::ManifestReaderTests"
            "::test_go_mod_direct_requirements_only"
        ),
    ),
    Limitation(
        description=(
            "The \"dependency must be imported\" filter applies to Python, JS/TS, and Go "
            "(other ecosystems count declared manifest dependencies)."
        ),
        scope="Import filter",
        test_node_id=(
            "tests/test_source_imports.py::ImportSyntaxTests"
            "::test_the_filter_languages_are_read_by_the_code_index"
        ),
    ),
    Limitation(
        description=(
            "Git `core.ignorecase` and global machine ignores (`core.excludesFile`) are not emulated; "
            "only workspace `.gitignore` files and `.git/info/exclude` are read."
        ),
        scope="Git ignore scope",
        test_node_id=(
            "tests/test_infra_libraries.py"
            "::test_nested_gitignore_info_exclude_and_character_class_without_git"
        ),
    ),
    Limitation(
        description=(
            "Prisma schemas (`.prisma`) are not parsed in 1.0.0 because no pure-Python offline library exists "
            "(no hand-written parser, no runtime download); files stay `unparsed` and related demands stay \"undetermined\"."
        ),
        scope="Prisma",
        test_node_id=(
            "tests/test_stage1_framework_demands.py::PersistenceModelTests"
            "::test_out_of_scope_persistence_is_not_modelled"
        ),
    ),
    Limitation(
        description=(
            "Helm templates (`{{ }}`) are not valid YAML and are not parsed in 1.0.0 (reported as `parse_error`), "
            "alongside Kustomize, Pulumi, CloudFormation, CDK, and Serverless Framework."
        ),
        scope="IaC templates",
        test_node_id=(
            "tests/test_stage1_parsers.py::SchemaTests"
            "::test_unrelated_json_is_undecided_and_broken_yaml_is_reported"
        ),
    ),
)

KEPT_READERS: tuple[KeptReader, ...] = (
    KeptReader(
        format_name="`go.mod`",
        module="architect_framework/application/stages/stage0_facts.py",
        symbol="_go_mod",
        reason="No standard offline Python library for `go.mod`; simple line-oriented grammar following the Go module spec.",
    ),
    KeptReader(
        format_name="`build.gradle` (Groovy)",
        module="architect_framework/application/stages/stage0_facts.py",
        symbol="_gradle",
        reason="`ast-grep-py` does not ship a Groovy grammar (`build.gradle.kts` is parsed via Kotlin AST through `ast-grep-py`).",
    ),
    KeptReader(
        format_name="Mermaid (`.mmd`, `.mermaid`)",
        module="architect_framework/application/stages/stage1_parsers_diagram.py",
        symbol="DiagramParser",
        reason="No suitable pure-Python offline parser without pulling heavy JS/native runtimes; supports line-by-line recovery.",
    ),
    KeptReader(
        format_name="PlantUML / C4-PlantUML (`.puml`, `.plantuml`, `.iuml`)",
        module="architect_framework/application/stages/stage1_parsers_plantuml.py",
        symbol="parse_plantuml",
        reason="No pure-Python offline parser without Java/Graphviz dependencies; supports line recovery and C4-PlantUML macros.",
    ),
)


def load_dp01(dp01_path: Path | None = None) -> dict[str, Any]:
    """Load ``contracts/dp/DP-01.yml`` as a mapping."""
    path = dp01_path or (REPO_ROOT / "contracts" / "dp" / "DP-01.yml")
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"DP-01 contract is not a YAML mapping: {path}")
    return raw


def load_lock_versions(lock_path: Path | None = None) -> dict[str, str]:
    """Read pinned ``name==version`` entries from ``requirements.lock.txt``."""
    path = lock_path or (REPO_ROOT / "requirements.lock.txt")
    versions: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        match = _LOCK_LINE_RE.match(line)
        if match:
            versions[match.group(1).lower()] = match.group(2)
    return versions


def _dp01_source_languages(dp01: Mapping[str, Any]) -> dict[str, list[str]]:
    """Map each DP-01 ``role: source`` language key to its sorted extensions."""
    vocab = dp01.get("fact_vocabulary") or {}
    suffixes = vocab.get("suffixes") or {}
    by_lang: dict[str, list[str]] = defaultdict(list)
    for ext, meta in suffixes.items():
        if not isinstance(meta, Mapping):
            continue
        if meta.get("role") == "source" and isinstance(meta.get("language"), str) and meta["language"].strip():
            by_lang[meta["language"].strip().lower()].append(str(ext).lower())
    return {lang: sorted(set(exts)) for lang, exts in sorted(by_lang.items())}


def _language_syntaxes(
    language: str,
    suffixes: Iterable[str],
    registry_suffixes: Mapping[str, str],
    code_index_by_suffix: Mapping[str, str],
) -> set[str]:
    """Collect the model syntax identifiers corresponding to ``language``."""
    syntaxes = {language.lower()}
    for ext in suffixes:
        low = ext.lower()
        if low in registry_suffixes:
            mapped = code_index_by_suffix.get(low)
            if mapped:
                syntaxes.add(mapped.lower())
            if low == ".tsx":
                syntaxes.add("tsx")
    return syntaxes


def derive_language_level(
    language: str,
    suffixes: Iterable[str],
    registry_suffixes: Mapping[str, str],
    models: Sequence[FrameworkModel],
    code_index_by_suffix: Mapping[str, str] | None = None,
) -> str:
    """Derive a source language's reading level without manual declaration."""
    ext_list = [e.lower() for e in suffixes]
    if not any(ext in registry_suffixes for ext in ext_list):
        return LEVEL_BELOW_CUT
    code_map = CODE_INDEX_LANGUAGE_BY_SUFFIX if code_index_by_suffix is None else code_index_by_suffix
    syntaxes = _language_syntaxes(language, ext_list, registry_suffixes, code_map)
    for model in models:
        if syntaxes & {lang.lower() for lang in model.languages}:
            return LEVEL_FRAMEWORK
    return LEVEL_STRUCTURE


def extract_model_tokens(model: FrameworkModel) -> tuple[str, ...]:
    """Return every evidence token a framework model can emit or augment."""
    emit = model.emit
    raw = (
        *emit.tokens,
        *emit.absolute_tokens,
        *emit.relative_tokens,
        *emit.augment,
        *emit.augment_remove,
    )
    return tuple(sorted(set(raw)))


def _format_evidence_kinds(tokens: Iterable[str]) -> str:
    """Format evidence categories (derived from tokens) alongside the exact token names."""
    tok_set = sorted(set(tokens))
    if not tok_set:
        return "—"
    cats = {_TOKEN_CATEGORY.get(tok, tok) for tok in tok_set}
    ordered_cats = [c for c in _CATEGORY_ORDER if c in cats] + sorted(c for c in cats if c not in _CATEGORY_ORDER)
    cat_part = ", ".join(ordered_cats)
    tok_part = ", ".join(f"`{t}`" for t in tok_set)
    return f"{cat_part} ({tok_part})"


def _version_label(package: str, lock_versions: Mapping[str, str], display: str | None = None) -> str:
    label = display or package
    ver = lock_versions.get(package.lower())
    return f"`{label} {ver}`" if ver else f"`{label}` (unpinned in lock)"


def _render_level_definitions() -> list[str]:
    return [
        "### 1. Five Reading Levels in 1.0.0",
        "",
        f"- **`{LEVEL_FRAMEWORK}`**: Source language registered in Stage 1/`CodeIndexPort` with at least one model in `FRAMEWORK_MODELS` that emits typed architectural evidence.",
        f"- **`{LEVEL_STRUCTURE}`**: Source language registered in Stage 1/`CodeIndexPort` for symbols, members, containment, and imports, without framework-specific models yet.",
        f"- **`{LEVEL_FORMAT}`**: Non-programming declarative, schema, document, or infrastructure format read directly by a dedicated parser or `ast-grep-py`.",
        f"- **`{LEVEL_MANIFEST}`**: Project/dependency manifest read only by Stage 0 for dependency extraction; does not emit Stage 1 structural units.",
        f"- **`{LEVEL_BELOW_CUT}`**: Language declared in `DP-01` (`role: source`) without a Stage 1 registry suffix in 1.0.0; files stay `unparsed` and related conclusions remain \"undetermined\".",
    ]


def _render_language_table(
    source_langs: Mapping[str, list[str]],
    registry_suffixes: Mapping[str, str],
    code_index_by_suffix: Mapping[str, str],
    models: Sequence[FrameworkModel],
    lock_versions: Mapping[str, str],
    codegraph_version: str,
) -> list[str]:
    astgrep_ver = lock_versions.get("ast-grep-py", "")
    astgrep_text = f"`ast-grep-py {astgrep_ver}`" if astgrep_ver else "`ast-grep-py`"
    cg_text = f"`codegraph {codegraph_version}`"
    lines = [
        "### 2. Programming Languages (Derived from `DP-01`, Stage 1 Registry & `FRAMEWORK_MODELS`)",
        "",
        "| Language | Extensions | Reading Level | Tools & Versions | Modeled Frameworks |",
        "|---|---|---|---|---|",
    ]
    level_rank = {LEVEL_FRAMEWORK: 0, LEVEL_STRUCTURE: 1, LEVEL_BELOW_CUT: 2}
    rows: list[tuple[int, str, str, str, str, str]] = []
    for lang, exts in source_langs.items():
        level = derive_language_level(lang, exts, registry_suffixes, models, code_index_by_suffix)
        syntaxes = _language_syntaxes(lang, exts, registry_suffixes, code_index_by_suffix)
        fw_ids = sorted(
            {
                m.model_id.split(".", 1)[0]
                for m in models
                if syntaxes & {x.lower() for x in m.languages}
            }
        )
        display = _LANGUAGE_LABELS.get(lang, lang)
        exts_cell = ", ".join(f"`{e}`" for e in exts)
        tools_cell = "— (`unparsed`)" if level == LEVEL_BELOW_CUT else f"{cg_text}, {astgrep_text}"
        fw_cell = ", ".join(f"`{fid}`" for fid in fw_ids) if fw_ids else "—"
        rows.append((level_rank[level], display.lower(), display, exts_cell, level, f"{tools_cell} | {fw_cell}"))
    for _, _, display, exts_cell, level, tail in sorted(rows):
        lines.append(f"| **{display}** | {exts_cell} | `{level}` | {tail} |")
    return lines


def _render_formats_and_manifests(
    dp01: Mapping[str, Any],
    registry_suffixes: Mapping[str, str],
    code_index_by_suffix: Mapping[str, str],
    models: Sequence[FrameworkModel],
    lock_versions: Mapping[str, str],
    codegraph_version: str,
) -> list[str]:
    vocab = dp01.get("fact_vocabulary") or {}
    dp_names = vocab.get("names") or {}
    dp_suffixes = vocab.get("suffixes") or {}

    sqlglot_tool = _version_label("sqlglot", lock_versions)
    pyyaml_tool = _version_label("pyyaml", lock_versions, "PyYAML")
    proto_tool = _version_label("proto-schema-parser", lock_versions)
    gql_tool = _version_label("graphql-core", lock_versions)
    docker_tool = _version_label("dockerfile-parse", lock_versions)
    md_tool = _version_label("markdown-it-py", lock_versions)
    md_plug = lock_versions.get("mdit-py-plugins")
    if md_plug:
        md_tool = f"{md_tool} + `mdit-py-plugins {md_plug}`"
    astgrep_tool = _version_label("ast-grep-py", lock_versions)

    proto_active = ".proto" in registry_suffixes
    gql_active = ".graphql" in registry_suffixes
    docker_active = ".dockerfile" in registry_suffixes or bool(
        isinstance(dp_names.get("Dockerfile"), Mapping) and dp_names["Dockerfile"].get("parser") == "dockerfile"
    )
    has_tf_models = any("hcl" in {x.lower() for x in m.languages} for m in models)
    sfc_exts = sorted(e for e in (".vue", ".svelte", ".astro") if e in code_index_by_suffix)
    sfc_note = (
        f"`codegraph {codegraph_version}` reads `<script>` ({', '.join(f'`{e}`' for e in sfc_exts)}) + "
        f"{astgrep_tool} (`html` grammar); `.razor`/`.cshtml` are not parsed (`unparsed`)"
    )

    format_rows: list[tuple[str, str, str, str]] = [
        ("SQL DDL", "`.sql`, `.ddl`", LEVEL_FORMAT, f"{sqlglot_tool} (tables, columns, `CHECK IN`, `ENUM`, `FK`, `VIEW`, `$$`)"),
        ("OpenAPI / Swagger 2 / JSON Schema / Avro", "`.yaml`, `.yml`, `.json`, `.avsc`", LEVEL_FORMAT, f"{pyyaml_tool} & stdlib `json`"),
        (
            "Protocol Buffers",
            "`.proto`",
            LEVEL_FORMAT if proto_active else "parser disabled",
            f"{proto_tool} (service/RPC, message, enum; `proto`/`protobuf` fences)",
        ),
        (
            "GraphQL SDL & Operations",
            "`.graphql`, `.graphqls`, `.gql`",
            LEVEL_FORMAT if gql_active else "parser disabled",
            f"{gql_tool} (root fields, type/interface/input, enum, client operations)",
        ),
        ("AsyncAPI (2.x / 3.x)", "`.yaml`, `.yml`, `.json`", LEVEL_FORMAT, f"{pyyaml_tool} (channels/operations `published_event`/`consumed_event`)"),
        (
            "Dockerfile",
            "`Dockerfile`, `*.dockerfile`",
            LEVEL_FORMAT if docker_active else "parser disabled",
            f"{docker_tool} (`build_stage`, `exposed_port` with `undecided_reason`; never emits `deployable_unit`)",
        ),
        ("Prisma Schema", "`.prisma`", "unparsed", "Not parsed in 1.0.0 (`unparsed`; no pure-Python offline parser)"),
        ("Markdown & Documents", "`.md`, `.markdown`, `.rst`, `.txt`", LEVEL_FORMAT, f"{md_tool} (headings, front matter, code fences with source coordinates)"),
        ("Mermaid", "`.mmd`, `.mermaid`", LEVEL_FORMAT, "Hand-written reader (`stage1_parsers_diagram.py`, line-by-line recovery)"),
        ("PlantUML / C4-PlantUML", "`.puml`, `.plantuml`, `.iuml`", LEVEL_FORMAT, "Hand-written reader (`stage1_parsers_plantuml.py`, line-by-line recovery)"),
        (
            "Kubernetes & Docker Compose",
            "`.yaml`, `.yml`, `compose.y*ml`, `docker-compose.y*ml`",
            LEVEL_FORMAT,
            f"{pyyaml_tool} (core K8s workloads & Compose `services` -> `deployable_unit`; CRDs/other `undecided`)",
        ),
        (
            "HCL / Terraform",
            "`.tf`, `.hcl`, `.tfvars`",
            LEVEL_FORMAT,
            f"{astgrep_tool}" + (" + Terraform `resource`/`data` models on `.tf`" if has_tf_models else " (HCL blocks and syntax validation)"),
        ),
        ("HTML & SFC Markup", "`.html`, `.htm`, `.vue`, `.svelte`, `.astro`", LEVEL_FORMAT, sfc_note),
    ]

    lines = [
        "### 3. Formats (`format`), Manifests (`manifest`) & Scripts/Templates",
        "",
        "#### Non-Programming Formats",
        "",
        "| Format | Files / Extensions | Reading Level | Tooling & Notes |",
        "|---|---|---|---|",
    ]
    for fmt, exts, lvl, note in format_rows:
        lines.append(f"| **{fmt}** | {exts} | `{lvl}` | {note} |")

    manifest_entries: list[tuple[str, str]] = []
    for name, meta in sorted(dp_names.items()):
        if isinstance(meta, Mapping) and meta.get("role") == "manifest":
            manifest_entries.append((str(name), str(meta.get("parser") or "—")))
    for ext, meta in sorted(dp_suffixes.items()):
        if isinstance(meta, Mapping) and meta.get("role") == "manifest":
            manifest_entries.append((f"*{ext}", str(meta.get("parser") or "—")))

    lines.extend(
        [
            "",
            "#### `manifest` Files (Stage 0 Dependency Extraction Only)",
            "",
            "| File / Pattern | Stage 0 Parser | Notes |",
            "|---|---|---|",
        ]
    )
    for target, parser_name in manifest_entries:
        lines.append(f"| `{target}` | `{parser_name}` | Stage 0 dependency extraction only; emits no Stage 1 structural units |")

    scripts = sorted(
        str(ext) for ext, meta in dp_suffixes.items() if isinstance(meta, Mapping) and meta.get("role") == "script"
    )
    templates = sorted(
        str(ext) for ext, meta in dp_suffixes.items() if isinstance(meta, Mapping) and meta.get("role") == "template"
    )
    script_list = ", ".join(f"`{s}`" for s in scripts) if scripts else "—"
    template_list = ", ".join(f"`{t}`" for t in templates) if templates else "—"
    lines.extend(
        [
            "",
            (
                f"- **Scripts & Templates (`role: script` / `role: template`):** counted as sources without structural "
                f"extraction — `script`: {script_list}; `template`: {template_list} "
                f"(`hx-*` attributes in HTML/templates may still be extracted by the `htmx` model via `HtmlModelParser`)."
            ),
        ]
    )
    return lines


def _render_framework_table(models: Sequence[FrameworkModel]) -> list[str]:
    """Render one row per framework ID group derived from ``FRAMEWORK_MODELS`` (no URLs)."""
    grouped_families: dict[str, set[str]] = defaultdict(set)
    grouped_langs: dict[str, set[str]] = defaultdict(set)
    grouped_tokens: dict[str, set[str]] = defaultdict(set)
    grouped_counts: dict[str, int] = defaultdict(int)

    for model in models:
        fw_key = model.model_id.split(".", 1)[0]
        grouped_families[fw_key].add(model.framework)
        grouped_langs[fw_key].update(lang.lower() for lang in model.languages)
        grouped_tokens[fw_key].update(extract_model_tokens(model))
        grouped_counts[fw_key] += 1

    lines = [
        "### 4. Modeled Frameworks (`FRAMEWORK_MODELS`)",
        "",
        "Official framework references are mapped via `doc_key` in `tests/framework_model_docs.py` (no hardcoded URLs in runtime code).",
        "",
        "| Framework (`model_id` prefix) | Model Group | Languages / Syntax | Evidence Categories (from `emit`) | Models |",
        "|---|---|---|---|---|",
    ]
    for fw_key in sorted(grouped_counts):
        fams = ", ".join(f"`{f}`" for f in sorted(grouped_families[fw_key]))
        langs = ", ".join(f"`{lang}`" for lang in sorted(grouped_langs[fw_key]))
        ev = _format_evidence_kinds(grouped_tokens[fw_key])
        lines.append(f"| `{fw_key}` | {fams} | {langs} | {ev} | {grouped_counts[fw_key]} |")
    return lines


def _render_below_cut(
    source_langs: Mapping[str, list[str]],
    registry_suffixes: Mapping[str, str],
    code_index_by_suffix: Mapping[str, str],
    models: Sequence[FrameworkModel],
) -> list[str]:
    below_langs = [
        (lang, exts)
        for lang, exts in source_langs.items()
        if derive_language_level(lang, exts, registry_suffixes, models, code_index_by_suffix) == LEVEL_BELOW_CUT
    ]
    lines = [
        "### 5. Below-Cut Languages & Frameworks (1.0.0 Scope Rules)",
        "",
        "- **Language cut:** `>= 5%` in Stack Overflow 2026 with architectural structure (excludes Assembly, CSS; Bash/Shell and PowerShell are classified as `role: script`).",
        "- **Web framework cut:** `F1` = `>= 5%` in SO 2026 for an in-scope language; `F2` = where no framework reaches `5%`, include `>= 10%` from the ecosystem survey (Go: JetBrains State of Go 2026 — Gin 48%, `net/http` 46%, chi 15%, Echo 13%, Fiber 13%), or the top SO 2026 entry where no dedicated survey exists (Rust: Axum 3.6%).",
        "- **ORM / Client / Messaging / Auth cut:** follows official documentation of in-scope frameworks (Go ORM uses GORM; clients cover stdlib + official SDKs + Python `requests`).",
        "",
        "#### Below-Cut Languages (Derived from `DP-01`)",
        "",
    ]
    if below_langs:
        for lang, exts in below_langs:
            display = _LANGUAGE_LABELS.get(lang, lang)
            ext_str = ", ".join(f"`{e}`" for e in exts)
            note = _BELOW_CUT_LANGUAGE_NOTES.get(lang, "no suffix registered in Stage 1")
            lines.append(f"- **{display}** ({ext_str}): {note} — files stay `unparsed`, and related conclusions remain \"undetermined\".")
    else:
        lines.append("- *(No `role: source` languages fall outside the Stage 1 registry.)*")

    lines.extend(
        [
            "",
            "#### Below-Cut Frameworks (`BELOW_CUT_FRAMEWORKS` — Not Modeled in 1.0.0)",
            "",
            "| Framework | Survey Share | Cut Rule |",
            "|---|---|---|",
        ]
    )
    for item in BELOW_CUT_FRAMEWORKS:
        lines.append(f"| **{item.name}** | {item.survey} | {item.cut_rule} |")
    return lines


def _render_limitations() -> list[str]:
    lines = [
        "### 6. Known Limitations (`LIMITATIONS`)",
        "",
        "| Limitation | Scope | Pinned Regression Test (pytest node ID) |",
        "|---|---|---|",
    ]
    for lim in LIMITATIONS:
        lines.append(f"| {lim.description} | {lim.scope} | `{lim.test_node_id}` |")
    return lines


def _render_kept_readers() -> list[str]:
    lines = [
        "### 7. Kept Hand-Written Readers (`KEPT_READERS`)",
        "",
        "| Format | Module (`symbol`) | Rationale |",
        "|---|---|---|",
    ]
    for reader in KEPT_READERS:
        lines.append(f"| {reader.format_name} | `{reader.module}` (`{reader.symbol}`) | {reader.reason} |")
    return lines


def render_section(
    *,
    dp01: Mapping[str, Any] | None = None,
    registry_suffixes: Mapping[str, str] | None = None,
    code_index_by_suffix: Mapping[str, str] | None = None,
    models: Sequence[FrameworkModel] | None = None,
    lock_versions: Mapping[str, str] | None = None,
    codegraph_version: str | None = None,
) -> str:
    """Render the complete language & framework support section (without outer markers)."""
    dp01_data = load_dp01() if dp01 is None else dp01
    reg_suffixes = _SYNTAX_BY_SUFFIX if registry_suffixes is None else registry_suffixes
    cg_suffixes = CODE_INDEX_LANGUAGE_BY_SUFFIX if code_index_by_suffix is None else code_index_by_suffix
    active_models = FRAMEWORK_MODELS if models is None else models
    locks = load_lock_versions() if lock_versions is None else lock_versions
    cg_ver = CODEGRAPH_EXPECTED_VERSION if codegraph_version is None else codegraph_version

    source_langs = _dp01_source_languages(dp01_data)

    blocks: list[list[str]] = [
        [
            "## Language & Framework Reading Coverage in 1.0.0",
            "",
            (
                "> Auto-generated from source (`contracts/dp/DP-01.yml`, `CODE_INDEX_LANGUAGE_BY_SUFFIX`, "
                "`stage1_parsers`, `FRAMEWORK_MODELS`, `requirements.lock.txt`) via "
                "`python scripts/render_language_support.py --write`. Do not edit manually between the markers; "
                "verify drift with `python scripts/render_language_support.py --check`."
            ),
        ],
        _render_level_definitions(),
        _render_language_table(source_langs, reg_suffixes, cg_suffixes, active_models, locks, cg_ver),
        _render_formats_and_manifests(dp01_data, reg_suffixes, cg_suffixes, active_models, locks, cg_ver),
        _render_framework_table(active_models),
        _render_below_cut(source_langs, reg_suffixes, cg_suffixes, active_models),
        _render_limitations(),
        _render_kept_readers(),
    ]
    return "\n\n".join("\n".join(block) for block in blocks) + "\n"


def update_readme_text(readme_text: str, section: str) -> str:
    """Insert or replace ONLY the marked section in ``readme_text``, leaving everything else untouched."""
    marked = f"{START_MARKER}\n{section.strip()}\n{END_MARKER}"
    has_start = START_MARKER in readme_text
    has_end = END_MARKER in readme_text
    if has_start != has_end:
        raise ValueError("README contains only one of the language-support markers; refusing to modify.")
    if has_start and has_end:
        start_idx = readme_text.index(START_MARKER)
        end_idx = readme_text.index(END_MARKER)
        if end_idx < start_idx:
            raise ValueError("README language-support markers appear in inverted order.")
        return readme_text[:start_idx] + marked + readme_text[end_idx + len(END_MARKER) :]

    anchor_idx = readme_text.find(ANCHOR_HEADING)
    if anchor_idx < 0:
        raise ValueError(f"Anchor heading not found in README: {ANCHOR_HEADING!r}")
    return readme_text[:anchor_idx] + marked + "\n\n---\n\n" + readme_text[anchor_idx:]


def sync_readme(
    readme_path: Path,
    *,
    write: bool = False,
    check: bool = False,
    dp01: Mapping[str, Any] | None = None,
    registry_suffixes: Mapping[str, str] | None = None,
    code_index_by_suffix: Mapping[str, str] | None = None,
    models: Sequence[FrameworkModel] | None = None,
    lock_versions: Mapping[str, str] | None = None,
    codegraph_version: str | None = None,
) -> tuple[bool, str]:
    """Compare or update ``readme_path`` against the freshly rendered language support section."""
    if not readme_path.is_file():
        raise FileNotFoundError(f"README not found: {readme_path}")
    current = readme_path.read_text(encoding="utf-8")
    section = render_section(
        dp01=dp01,
        registry_suffixes=registry_suffixes,
        code_index_by_suffix=code_index_by_suffix,
        models=models,
        lock_versions=lock_versions,
        codegraph_version=codegraph_version,
    )
    expected = update_readme_text(current, section)
    if current == expected:
        return True, ""

    diff = "".join(
        difflib.unified_diff(
            current.splitlines(keepends=True),
            expected.splitlines(keepends=True),
            fromfile=f"{readme_path.name} (current)",
            tofile=f"{readme_path.name} (expected)",
        )
    )
    if check and not write:
        return False, diff
    if write:
        with readme_path.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(expected)
        return True, diff
    return False, diff


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Render or drift-check the README language & framework support section."
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true", help="Update the marked section in README.md.")
    mode.add_argument(
        "--check",
        action="store_true",
        help="Verify README.md matches rendered output; print unified diff and exit 1 on drift.",
    )
    parser.add_argument(
        "--readme",
        type=Path,
        default=REPO_ROOT / "README.md",
        help="Path to README.md (default: repository README.md).",
    )
    parser.add_argument(
        "--dp01",
        type=Path,
        default=None,
        help="Optional override path to contracts/dp/DP-01.yml.",
    )
    parser.add_argument(
        "--lock",
        type=Path,
        default=None,
        help="Optional override path to requirements.lock.txt.",
    )
    args = parser.parse_args(argv)

    try:
        dp01_data = load_dp01(args.dp01) if args.dp01 is not None else None
        locks = load_lock_versions(args.lock) if args.lock is not None else None
        ok, diff = sync_readme(
            args.readme.resolve(),
            write=args.write,
            check=args.check,
            dp01=dp01_data,
            lock_versions=locks,
        )
    except (OSError, ValueError, yaml.YAMLError) as exc:
        sys.stderr.write(f"ERROR: {exc}\n")
        return 1

    if args.check:
        if not ok:
            sys.stderr.write(diff)
            if diff and not diff.endswith("\n"):
                sys.stderr.write("\n")
            sys.stderr.write(
                "ERROR: README language-support section is out of sync.\n"
                "Run: python scripts/render_language_support.py --write\n"
            )
            return 1
        sys.stdout.write(f"OK: {args.readme} language-support section is in sync.\n")
        return 0

    status = "UPDATED" if diff else "UNCHANGED"
    sys.stdout.write(f"{status}: {args.readme} language-support section.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
