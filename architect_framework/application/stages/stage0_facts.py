"""Typed facts about a project, with the file and line each one comes from (task M2-02).

Stage 0 reads the sources once and records what is structurally there: manifests and their dependencies, file
roles and languages, imports, infrastructure resources, schema objects, directory names and document headings.
Imports come from one code index of the code files through ``CodeIndexPort`` (``source_imports``); a file whose
imports were not all read is recorded with the ``imports_unread`` role, never as a file that imports nothing.
A fact is never a guess about meaning. What a fact is *about* is decided later, by a frame's ``selection``
conditions or by a reviewer; the file roles and parsers come from ``fact_vocabulary`` in ``contracts/dp/DP-01.yml``.
"""

from __future__ import annotations

import hashlib
import json
import tomllib
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Iterable, Mapping

import defusedxml.ElementTree as DET
from defusedxml import DefusedXmlException
from packaging.requirements import InvalidRequirement, Requirement

from architect_framework.application import markdown_meta, ports as app_ports
from architect_framework.application.stages.source_imports import read_import_lines
from architect_framework.application.stages.stage0_manifest_parsers import (
    TERRAFORM_BLOCK_RULE,
    literal_text,
    match_syntax,
    parse_cargo,
    parse_composer,
    parse_dockerfile,
    parse_gemfile,
    parse_go_mod,
    parse_gradle,
    parse_gradle_catalog,
    parse_gradle_kts,
)
from architect_framework.application.stages.stage0_scanner import decode_source_bytes
from architect_framework.application.stages.sql_statements import statements
from architect_framework.application.evidence_vocabulary import evidence_kinds
from architect_framework.domain.utils.credential_patterns import is_secret_path

MAX_BYTES = 512_000
FACT_KINDS = (
    "file_role",
    "language",
    "dependency",
    "import",
    "infra_resource",
    "schema_object",
    "directory",
    "heading",
    "goal",
    "module", "section",
)


@dataclass(frozen=True)
class Fact:
    id: str
    kind: str
    value: str
    path: str
    line: int

    def provenance(self) -> dict[str, Any]:
        return {
            "extractor": "FactExtractor",
            "kind": self.kind,
            "path": self.path or "goal",
            "line": self.line,
        }

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["provenance"] = self.provenance()
        return payload


def _line_of(text: str, needle: str) -> int:
    for number, line in enumerate(text.splitlines(), 1):
        if needle in line:
            return number
    return 1


def _norm_dep(name: str) -> str:
    """An npm package name as a fact value: a ``package.json`` key is the name itself, scope included."""
    return name.strip().lower()


def _package_json(text: str) -> Iterable[tuple[str, str]]:
    data = json.loads(text)
    for key in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
        for name in data.get(key) or {}:
            yield "dependency", _norm_dep(name)


def _pep508(specs: Iterable[str]) -> Iterable[tuple[str, str]]:
    """The name of each PEP 508 requirement; a bad one is skipped and the first such error is raised once, at the end."""
    error: InvalidRequirement | None = None
    for spec in specs:
        try:
            name = Requirement(spec).name
        except InvalidRequirement as exc:
            error = error or exc
            continue
        yield "dependency", name.lower()
    if error is not None:
        raise error


def _pip_lines(text: str) -> Iterable[str]:
    """The requirement on each line of a pip requirements file: a line continued by ``\\`` is joined, a comment (``#``
    at the start of a word) and the options after the requirement (``--hash=...``) are cut, and an option line (``-r``,
    ``-e``, ``--index-url``) is dropped."""
    for line in text.replace("\\\n", " ").splitlines():
        words: list[str] = []
        for word in line.split():
            if word.startswith(("#", "--")):
                break
            words.append(word)
        if words and not words[0].startswith("-"):
            yield " ".join(words)


def _requirements(text: str) -> Iterable[tuple[str, str]]:
    return _pep508(_pip_lines(text))


def _pyproject(text: str) -> Iterable[tuple[str, str]]:
    data = tomllib.loads(text)
    project = data.get("project") or {}
    specs = [*(project.get("dependencies") or []), *((data.get("build-system") or {}).get("requires") or [])]
    for group in (project.get("optional-dependencies") or {}).values():
        specs.extend(group)
    for name in ((data.get("tool") or {}).get("poetry") or {}).get("dependencies") or {}:
        if name.lower() != "python":
            yield "dependency", name.lower()
    yield from _pep508(specs)


def _xml_root(text: str) -> Any:
    """The root of an untrusted XML manifest, parsed with defusedxml (DTD, entities, and externals forbidden)."""
    try:
        return DET.fromstring(text.lstrip("\ufeff"), forbid_dtd=True, forbid_entities=True, forbid_external=True)
    except (DefusedXmlException, DET.ParseError) as exc:
        raise ValueError(f"unsafe or malformed XML manifest: {exc}") from exc


def _local(tag: Any) -> str:
    """The local name of an element tag, without its namespace; a comment or processing instruction has none."""
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _pom(text: str) -> Iterable[tuple[str, str]]:
    root = _xml_root(text)
    for element in root.iter():
        if _local(element.tag) == "dependency":
            artifact = next((c.text.strip() for c in element if _local(c.tag) == "artifactId" and c.text), "")
            if artifact:
                yield "dependency", artifact.lower()
    kind = next((c.text.strip() for c in root if _local(c.tag) == "packaging" and c.text), "")
    if kind:
        yield "infra_resource", f"maven:packaging:{kind.lower()}"


def _csproj(text: str) -> Iterable[tuple[str, str]]:
    root = _xml_root(text)
    for sdk in (root.get("Sdk") or "").split(";"):
        if sdk.strip():
            yield "dependency", sdk.split("/", 1)[0].strip().lower()
    for element in root.iter():
        if _local(element.tag) in ("PackageReference", "FrameworkReference"):
            for name in (element.get("Include") or "").split(";"):
                if name.strip():
                    yield "dependency", name.strip().lower()


def _packages_config(text: str) -> Iterable[tuple[str, str]]:
    for element in _xml_root(text).iter():
        if _local(element.tag) == "package" and (element.get("id") or "").strip():
            yield "dependency", element.get("id", "").strip().lower()


def _compose(text: str) -> Iterable[tuple[str, str]]:
    for document in app_ports.get_yaml_parser().safe_load_all(text):
        yield from _compose_services(document)


def _compose_services(document: Any) -> Iterable[tuple[str, str]]:
    for name, service in ((document or {}).get("services") or {}).items():
        yield "infra_resource", f"compose:service:{name}"
        image = service.get("image") if isinstance(service, Mapping) else None
        if image:
            yield "infra_resource", f"compose:image:{str(image).split(':', 1)[0].lower()}"


def _terraform(text: str) -> Iterable[tuple[str, str]]:
    for block in match_syntax("hcl", text, TERRAFORM_BLOCK_RULE):
        kind, *labels = block.children()
        label = next((literal_text(c) for c in labels if c.kind() == "string_lit"), "")
        if label:
            yield "infra_resource", label.lower() if kind.text() != "module" else "terraform:module"


def _sql(text: str) -> Iterable[tuple[str, str]]:
    for statement in statements(text).statements:
        if statement.created in ("table", "view", "index"):
            yield "schema_object", f"sql:{statement.created}"


def _avro(text: str) -> Iterable[tuple[str, str]]:
    if json.loads(text).get("type") == "record":
        yield "schema_object", "avro:record"


def _markdown(text: str) -> Iterable[tuple[str, str]]:
    for heading in markdown_meta.headings(text, {1, 2, 3}):
        if heading.title:
            yield "heading", heading.title


def _yaml_kind(text: str) -> Iterable[tuple[str, str]]:
    for doc in app_ports.get_yaml_parser().safe_load_all(text):
        if isinstance(doc, Mapping) and doc.get("apiVersion") and doc.get("kind"):
            yield "infra_resource", f"k8s:{doc['kind']}"


def _gradle(text: str) -> Iterable[tuple[str, str]]:
    return parse_gradle(text)


def _go_mod(text: str) -> Iterable[tuple[str, str]]:
    return parse_go_mod(text)


PARSERS = {
    "package_json": _package_json,
    "requirements": _requirements,
    "pyproject": _pyproject,
    "pom": _pom,
    "gradle": _gradle,
    "gradle_kts": parse_gradle_kts,
    "gradle_catalog": parse_gradle_catalog,
    "go_mod": _go_mod,
    "cargo": parse_cargo,
    "csproj": _csproj,
    "packages_config": _packages_config,
    "composer": parse_composer,
    "gemfile": parse_gemfile,
    "compose": _compose,
    "dockerfile": parse_dockerfile,
    "terraform": _terraform,
    "sql_ddl": _sql,
    "avro": _avro,
    "markdown": _markdown,
    "yaml_kind": _yaml_kind,
}


# Files that mark their directory as a module boundary: Python package, Terraform module, npm package, Helm chart,
# Go module, Cargo crate, .NET project, Composer package and Bundler project.
MODULE_MARKERS = {
    "__init__.py": "python",
    ".tf": "terraform",
    "package.json": "npm",
    "Chart.yaml": "helm",
    "go.mod": "go",
    "Cargo.toml": "cargo",
    ".csproj": "dotnet",
    "composer.json": "composer",
    "Gemfile": "bundler",
}


class FactExtractor:
    def __init__(
        self,
        workspace_root: Path | str,
        contracts_repo: Any | None = None,
        code_index: app_ports.CodeIndexPort | None = None,
    ) -> None:
        self.root = Path(workspace_root).resolve()
        self.code_index = code_index
        repo = contracts_repo or app_ports.get_contract_repo()
        vocabulary = repo.load_file("dp/DP-01.yml")["fact_vocabulary"]
        self.names: Mapping[str, Mapping[str, str]] = vocabulary["names"]
        self.suffixes: Mapping[str, Mapping[str, str]] = vocabulary["suffixes"]
        self.test_dirs = frozenset(vocabulary.get("test_directories") or [])
        self._seen: set[tuple[str, str]] = set()
        self._facts: list[Fact] = []
        self._extra: list[tuple[str, str, str, int]] = []
        self._imports: dict[str, list[tuple[str, int]] | None] = {}

    def extract(self, rel_paths: Iterable[str], goal: str = "") -> list[Fact]:
        self._seen, self._facts, self._extra = set(), [], []
        rels = sorted(r for r in rel_paths if not is_secret_path(r))
        code = [r for r in rels if PurePosixPath(r).suffix.lower() in app_ports.CODE_INDEX_LANGUAGE_BY_SUFFIX]
        self._imports = read_import_lines(self._index(code), code) if code else {}
        for rel in rels:
            self._file(rel)
        if goal.strip():
            self._add("goal", goal.strip(), "", 0, unique=False)
        for kind, value, path, line in self._extra:
            self._add(kind, value, path, line)
        return list(self._facts)

    def _index(self, rel_paths: list[str]) -> app_ports.CodeIndexResult:
        """One code index of the code files: CodeGraph runs once per extraction, through ``CodeIndexPort``."""
        port = self.code_index
        if port is None:
            try:
                port = app_ports.get_code_index()
            except RuntimeError as exc:
                return app_ports.CodeIndexResult(available=False, error=str(exc))
        return port.index_workspace(self.root, rel_paths)

    def _entry_for(self, pure: PurePosixPath) -> Mapping[str, Any] | None:
        entry = self.names.get(pure.name) or self.suffixes.get(pure.suffix.lower())
        if entry is None:
            lower = pure.name.lower()
            if lower.startswith("dockerfile.") or lower.startswith("containerfile."):
                entry = self.names.get("Dockerfile")
        return entry

    def role_of(self, rel: str) -> str | None:
        """The role of one file by its name or suffix, from the vocabulary."""
        entry = self._entry_for(PurePosixPath(rel))
        return entry["role"] if entry else None

    def _add(self, kind: str, value: str, path: str, line: int, *, unique: bool = True) -> None:
        key = (kind, value)
        if unique and key in self._seen:
            return
        self._seen.add(key)
        self._facts.append(Fact(f"F-{len(self._facts) + 1:04d}", kind, value, path, line))

    def _file(self, rel: str) -> None:
        pure = PurePosixPath(rel)
        entry = self._entry_for(pure)
        for part in pure.parts[:-1]:
            self._add("directory", part.lower(), rel, 1)
        if any(part in self.test_dirs for part in pure.parts[:-1]):
            self._add("file_role", "test", rel, 1)
        self._boundary(pure)
        if entry is not None:
            self._entry_facts(rel, entry)
        self._import_facts(rel)

    def _entry_facts(self, rel: str, entry: Mapping[str, Any]) -> None:
        self._add("file_role", entry["role"], rel, 1)
        for role in entry.get("also_roles") or []:
            self._add("file_role", role, rel, 1)
        if entry.get("language"):
            self._add("language", entry["language"], rel, 1)
        text = self._read(rel)
        if text is None:
            return
        parser = PARSERS.get(entry.get("parser", ""))
        if entry.get("parser") == "markdown":
            self._sections(rel, text)
        self._scan(rel, text, parser)

    def _import_facts(self, rel: str) -> None:
        if rel not in self._imports:
            return
        lines = self._imports[rel]
        if lines is None:
            self._add("file_role", "imports_unread", rel, 1)
        for name, line in lines or []:
            self._add("import", name, rel, max(line, 1))

    def _boundary(self, pure: PurePosixPath) -> None:
        """Queue a ``module`` fact for a directory that a manifest file marks as a module boundary."""
        marker = MODULE_MARKERS.get(pure.name) or MODULE_MARKERS.get(pure.suffix.lower())
        if marker and len(pure.parts) > 1:
            self._extra.append(("module", f"{marker}:{pure.parts[-2].lower()}", str(pure), 1))

    def _sections(self, rel: str, text: str) -> None:
        """Queue a ``section`` fact for each level 1 or 2 markdown heading."""
        for heading in markdown_meta.headings(text, {1, 2}):
            if heading.title:
                self._extra.append(("section", heading.title, rel, heading.line))

    def _scan(self, rel: str, text: str, parser: Any) -> None:
        pairs: list[tuple[str, str]] = []
        if parser is not None:
            try:
                for pair in parser(text):  # what a reader yielded before it failed is kept
                    pairs.append(pair)
            except (ValueError, SyntaxError, KeyError, AttributeError) as exc:
                self._add("file_role", f"unparsed:{type(exc).__name__}", rel, 1)
        for kind, value in pairs:
            self._add(kind, value, rel, _line_of(text, value.split(":")[-1] if kind != "heading" else value))

    def _read(self, rel: str) -> str | None:
        path = self.root / rel
        if not path.is_file() or path.is_symlink() or path.stat().st_size > MAX_BYTES:
            return None
        try:
            raw_bytes = path.read_bytes()
        except OSError:
            return None
        decoded = decode_source_bytes(raw_bytes)
        if decoded is None:
            self._add("file_role", "unparsed:encoding", rel, 1)
        return decoded


def facts_to_json(facts: Iterable[Fact]) -> dict[str, Any]:
    return {"schema_version": "aaf-source-facts/v1", "facts": [f.to_dict() for f in facts]}


@dataclass(frozen=True, slots=True)
class FactsRef:
    """Reference to persisted Stage 0 typed facts with provenance (SPEC_03 S03.0)."""

    path: str
    schema_version: str
    fact_count: int
    facts_sha256: str
    provenance: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize facts reference with provenance."""
        return {
            "path": self.path,
            "schema_version": self.schema_version,
            "fact_count": self.fact_count,
            "facts_sha256": self.facts_sha256,
            "provenance": dict(self.provenance),
        }


def facts_ref_for(
    facts: Iterable[Fact],
    *,
    rel_path: str = "",
    source_snapshot_sha256: str = "",
    raw_bytes: bytes | None = None,
) -> dict[str, Any]:
    """Build a provenance-carrying `facts_ref` section for the Stage 0 passport (SPEC_03 S03.0)."""
    fact_list = list(facts)
    content = (
        raw_bytes
        if raw_bytes is not None
        else json.dumps(facts_to_json(fact_list), indent=2, ensure_ascii=False).encode("utf-8")
    )
    return FactsRef(
        path=rel_path,
        schema_version="aaf-source-facts/v1",
        fact_count=len(fact_list),
        facts_sha256=hashlib.sha256(content).hexdigest(),
        provenance={
            "extractor": "FactExtractor",
            "source_snapshot_sha256": source_snapshot_sha256,
            "fact_kinds": sorted({f.kind for f in fact_list}),
        },
    ).to_dict()


if False:  # pragma: no cover
    EVIDENCE_KINDS: frozenset[str]


def __getattr__(name: str) -> object:
    if name == "EVIDENCE_KINDS":
        return evidence_kinds()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = ["EVIDENCE_KINDS", "FACT_KINDS", "Fact", "FactExtractor", "FactsRef", "facts_ref_for", "facts_to_json"]
