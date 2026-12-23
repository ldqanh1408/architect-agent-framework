"""Application-owned outbound ports (Master Plan V32 §17.1).

`application` depends on `domain` and on these abstractions only — never on concrete
`infrastructure` adapters. Concrete adapters are instantiated at the composition root
(`interfaces`) or by the package bootstrap and bound here via `bind_*`, so stage
services resolve them with `get_*` at construction time.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Mapping, Protocol, Sequence, Union, runtime_checkable


@runtime_checkable
class ContractRepoPort(Protocol):
    def load(self, contract_id: str) -> Mapping[str, Any]: ...
    def load_file(self, relative_path: str) -> Any: ...
    def ids(self) -> list[str]: ...
    def validate(self, relative_path: str) -> list[str]: ...


@runtime_checkable
class HarnessRegistryPort(Protocol):
    def get(self, harness_id: str) -> dict[str, Any]: ...
    def detect(self, environ: Mapping[str, str] | None = None, workspace_root: Path | str | None = None) -> str: ...


@runtime_checkable
class JevGatewayPort(Protocol):
    def evaluate_decision(
        self,
        dp_id: str,
        subject: Any,
        deterministic_check: Callable[[Any], bool | None] | None = None,
        min_confidence: float = 0.60,
        allow_defaults: bool = False,
    ) -> Any: ...


@runtime_checkable
class ScannerPort(Protocol):
    ignored_dirs: set[str]

    def scan_path(self, target: Path | str) -> list[str]: ...
    def scan_text(self, text: str, label: str) -> list[str]: ...
    def redact_text(self, text: str, marker: str) -> str: ...


@runtime_checkable
class FrameCatalogPort(Protocol):
    exported_skills_dir: Path

    def enumerate_leaf_frames(self) -> list[dict[str, Any]]: ...
    def load_domain_archetypes(self) -> dict[str, Any]: ...
    def audit_frames_integrity(self) -> dict[str, Any]: ...
    def derived(self, run: Any = None, **kwargs: Any) -> dict[str, Any]: ...


@runtime_checkable
class AssetResolverPort(Protocol):
    origin_ledger: list[Any]

    def resolve(self, *args: Any, **kwargs: Any) -> Any: ...


# The code a code index reads (S25.60): the 14 D-LANG languages and the three hosts whose <script> it reads. A suffix
# outside this map (Dart, Scala, R, Nix, Elixir, Razor, ...) is never indexed and stays unparsed.
CODE_INDEX_LANGUAGE_BY_SUFFIX: dict[str, str] = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".mts": "typescript",
    ".cts": "typescript",
    ".tsx": "typescript",
    ".java": "java",
    ".kt": "kotlin",
    ".cs": "csharp",
    ".go": "go",
    ".rs": "rust",
    ".php": "php",
    ".rb": "ruby",
    ".rake": "ruby",
    ".c": "c",
    ".h": "c",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".cxx": "cpp",
    ".hpp": "cpp",
    ".hh": "cpp",
    ".hxx": "cpp",
    ".swift": "swift",
    ".lua": "lua",
    ".vue": "vue",
    ".svelte": "svelte",
    ".astro": "astro",
}
CODE_INDEX_MAX_BYTES = 4_194_304


def code_index_path(path: str) -> str | None:
    """The workspace-relative POSIX path a code index names a file by, or ``None`` for a path outside the workspace."""
    posix = PurePosixPath(str(path).replace("\\", "/"))
    parts = [part for part in posix.parts if part not in ("", ".")]
    if posix.is_absolute() or not parts or ".." in parts or ":" in parts[0]:
        return None
    return "/".join(parts)


@dataclass(frozen=True, order=True)
class CodeFile:
    path: str
    language: str
    node_count: int
    errors: str  # the index's own JSON text, empty when the file parsed


@dataclass(frozen=True, order=True)
class CodeNode:
    id: str
    kind: str
    name: str
    qualified_name: str
    file_path: str
    language: str
    start_line: int  # 1-based inclusive
    end_line: int


@dataclass(frozen=True, order=True)
class CodeEdge:
    source: str
    target: str
    kind: str
    resolved_by: str  # how the index resolved the edge ("import", "framework", "exact-match", ...); empty when unsaid
    line: int  # 0 when the index records none


@dataclass(frozen=True, order=True)
class CodeRef:
    from_node_id: str
    reference_name: str
    reference_kind: str
    line: int
    file_path: str


@dataclass(frozen=True)
class CodeIndexResult:
    """One read of a code index. ``available`` is False with an ``error`` when the index could not be read at all."""

    available: bool
    error: str = ""
    binary: str = ""
    version: str = ""
    files: tuple[CodeFile, ...] = ()
    nodes: tuple[CodeNode, ...] = ()
    edges: tuple[CodeEdge, ...] = ()
    unresolved_refs: tuple[CodeRef, ...] = ()


@runtime_checkable
class CodeIndexPort(Protocol):
    def probe(self, workspace_root: Path | str | None = None) -> CodeIndexResult: ...
    def index_workspace(
        self, workspace_root: Path | str, rel_paths: Sequence[str], mirror_dir: Path | str | None = None
    ) -> CodeIndexResult: ...
    def index_text(self, rel_path: str, text: str) -> CodeIndexResult: ...


class YamlParseError(ValueError):
    """YAML syntax or structure error raised across the YamlParserPort boundary."""


@dataclass
class YamlScalarNode:
    value: Any
    tag: str
    start_line: int
    end_line: int
    end_column: int


@dataclass
class YamlSequenceNode:
    value: tuple[YamlNode, ...]
    flow_style: bool
    start_line: int
    end_line: int
    end_column: int


@dataclass
class YamlMappingNode:
    value: tuple[tuple[YamlNode, YamlNode], ...]
    flow_style: bool
    start_line: int
    end_line: int
    end_column: int


YamlNode = Union[YamlScalarNode, YamlSequenceNode, YamlMappingNode]


@runtime_checkable
class YamlParserPort(Protocol):
    def safe_load(self, text: str) -> Any: ...
    def safe_load_all(self, text: str) -> Iterator[Any]: ...
    def compose_all(self, text: str) -> list[YamlNode]: ...


_BOUND: dict[str, Any] = {}


def bind_ports(
    *,
    contract_repo: ContractRepoPort | None = None,
    jev_gateway: JevGatewayPort | None = None,
    scanner: ScannerPort | None = None,
    frame_catalog: FrameCatalogPort | None = None,
    asset_resolver: AssetResolverPort | None = None,
    harness_registry: HarnessRegistryPort | None = None,
    code_index: CodeIndexPort | None = None,
    yaml_parser: YamlParserPort | None = None,
) -> dict[str, Any]:
    """Bind concrete adapters (composition root / bootstrap). Returns previous bindings."""
    prev = dict(_BOUND)
    for name, val in (
        ("contract_repo", contract_repo),
        ("jev_gateway", jev_gateway),
        ("scanner", scanner),
        ("frame_catalog", frame_catalog),
        ("asset_resolver", asset_resolver),
        ("harness_registry", harness_registry),
        ("code_index", code_index),
        ("yaml_parser", yaml_parser),
    ):
        if val is not None:
            _BOUND[name] = val
    if contract_repo is not None:
        from architect_framework.domain.ports.contract_port import bind_contract_source

        bind_contract_source(contract_repo)
    return prev


def _get(name: str) -> Any:
    if name not in _BOUND:
        raise RuntimeError(
            f"no {name} adapter bound; the composition root (interfaces) or package bootstrap must call bind_ports() first"
        )
    return _BOUND[name]


def get_contract_repo() -> ContractRepoPort:
    return _get("contract_repo")


def get_jev_gateway() -> JevGatewayPort:
    return _get("jev_gateway")


def get_scanner() -> ScannerPort:
    return _get("scanner")


def get_frame_catalog() -> FrameCatalogPort:
    return _get("frame_catalog")


def get_asset_resolver() -> AssetResolverPort:
    return _get("asset_resolver")


def get_harness_registry() -> HarnessRegistryPort:
    return _get("harness_registry")


def get_code_index() -> CodeIndexPort:
    return _get("code_index")


def get_yaml_parser() -> YamlParserPort:
    return _get("yaml_parser")


__all__ = [
    "CODE_INDEX_LANGUAGE_BY_SUFFIX",
    "CODE_INDEX_MAX_BYTES",
    "AssetResolverPort",
    "CodeEdge",
    "CodeFile",
    "CodeIndexPort",
    "CodeIndexResult",
    "CodeNode",
    "CodeRef",
    "ContractRepoPort",
    "FrameCatalogPort",
    "HarnessRegistryPort",
    "JevGatewayPort",
    "ScannerPort",
    "YamlMappingNode",
    "YamlNode",
    "YamlParseError",
    "YamlParserPort",
    "YamlScalarNode",
    "YamlSequenceNode",
    "bind_ports",
    "code_index_path",
    "get_asset_resolver",
    "get_code_index",
    "get_contract_repo",
    "get_frame_catalog",
    "get_harness_registry",
    "get_jev_gateway",
    "get_scanner",
    "get_yaml_parser",
]
