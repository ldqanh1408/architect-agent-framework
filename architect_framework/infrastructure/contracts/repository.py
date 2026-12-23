"""Contract repository: declarative SSOT contract resolver and schema validator."""

from __future__ import annotations

import copy
import json
import threading
from pathlib import Path, PurePosixPath
from typing import Any, Mapping

from typing import TYPE_CHECKING

from architect_framework.domain.utils.lazy_import import lazy_module

if TYPE_CHECKING:
    import jsonschema
    from referencing.exceptions import Unresolvable
else:
    jsonschema = lazy_module("jsonschema")
    Unresolvable = lazy_module("referencing.exceptions").Unresolvable
import yaml

from architect_framework.domain.errors import SchemaError

INDEX = "contracts/index.yml"
_YAML_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


class _UniqueKeyLoader(_YAML_LOADER):  # type: ignore[misc,valid-type]
    """Safe YAML loader that rejects duplicate mapping keys (consistent with frame_catalog_io)."""

    def construct_mapping(self, node: Any, deep: bool = False) -> dict[Any, Any]:
        seen: set[Any] = set()
        for key_node, _value in node.value:
            try:
                key = self.construct_object(key_node, deep=True)
                hash(key)
            except TypeError:
                continue
            if key in seen:
                raise yaml.constructor.ConstructorError(
                    None, None, f"duplicate key {key!r}", key_node.start_mark
                )
            seen.add(key)
        return super().construct_mapping(node, deep)  # type: ignore[no-any-return]


def parse_yaml_string(text: str, *, label: str = "<memory>") -> Any:
    """Parse a YAML string with duplicate-key rejection, raising SchemaError on failure."""
    try:
        return yaml.load(text, Loader=_UniqueKeyLoader)
    except yaml.YAMLError as exc:
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"failed to parse YAML {label}: {exc}") from exc


def matches_contract_family(relative_path: str, glob_pattern: str) -> bool:
    """Match a family glob against the complete contract-relative POSIX path (S17.2)."""
    path = PurePosixPath(relative_path)
    if path.is_absolute() or path.as_posix() != relative_path or ".." in path.parts or "\\" in relative_path:
        return False
    return (PurePosixPath("/") / path).match(f"/{glob_pattern}")


class ContractRepository:
    """Thread-safe, schema-validating repository of declarative contracts in contracts/."""

    def __init__(self, root: Path | str) -> None:
        self.root = Path(root).resolve()
        self._lock = threading.Lock()
        self._cache: dict[str, tuple[tuple[int, int], Any]] = {}
        self._validators: dict[str, tuple[tuple[int, int], Any]] = {}
        index = self._read(self.root / INDEX, "index")
        self._entries: dict[str, Mapping[str, Any]] = dict(index.get("contracts") or {})
        self._families: list[Mapping[str, Any]] = list(index.get("families") or [])

    def ids(self) -> list[str]:
        return sorted(self._entries)

    def path(self, contract_id: str) -> Path:
        entry = self._entries.get(contract_id)
        if entry is None:
            raise SchemaError(
                "ERR-SCHEMA-VALIDATION-FAILED", f"unknown contract {contract_id!r}; declare it in {INDEX}"
            )
        return self.root / "contracts" / entry["path"]

    def schema_for(self, relative_path: str) -> str | None:
        for entry in self._entries.values():
            if entry["path"] == relative_path:
                return entry.get("schema")
        for family in self._families:
            if matches_contract_family(relative_path, family["glob"]):
                return family.get("schema")
        return None

    def is_indexed(self, relative_path: str) -> bool:
        return any(e["path"] == relative_path for e in self._entries.values()) or any(
            matches_contract_family(relative_path, f["glob"]) for f in self._families
        )

    def _load_dynamic_skill_contract(self, contract_id: str) -> Mapping[str, Any]:
        skill_root = self.root / "exported_skills"
        if not skill_root.is_dir():
            raise SchemaError(
                "ERR-SCHEMA-VALIDATION-FAILED",
                f"cannot assemble {contract_id}: bundled skill root not found at {skill_root}",
            )
        from architect_framework.infrastructure.skills.catalog_deriver import (  # noqa: PLC0415
            assemble_document_tree_from_root,
            assemble_page_classes_from_root,
        )

        if contract_id == "document-tree":
            schema_path = self.root / "contracts" / "schemas" / "document-tree.schema.json"
            return assemble_document_tree_from_root(skill_root, schema_path)
        schema_path = self.root / "contracts" / "schemas" / "page-classes.schema.json"
        return assemble_page_classes_from_root(skill_root, schema_path)

    def load(self, contract_id: str) -> Mapping[str, Any]:
        if contract_id in ("document-tree", "page-classes") and contract_id not in self._entries:
            return self._load_dynamic_skill_contract(contract_id)
        return copy.deepcopy(self._load_path(self.path(contract_id), self._entries[contract_id]["path"], contract_id))

    def load_file(self, relative_path: str) -> Any:
        if not self.is_indexed(relative_path):
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"contracts/{relative_path} is not declared in {INDEX}")
        return copy.deepcopy(self._load_path(self.root / "contracts" / relative_path, relative_path, relative_path))

    def validate(self, relative_path: str) -> list[str]:
        data = self._read(self.root / "contracts" / relative_path, relative_path)
        return self._violations(relative_path, data)

    @staticmethod
    def parse_yaml_string(text: str) -> Any:
        """Parse a YAML string using the duplicate-key-rejecting safe loader."""
        return parse_yaml_string(text)

    @staticmethod
    def load_yaml_file(path: Path | str) -> Any:
        """Read and parse a YAML file using the duplicate-key-rejecting safe loader."""
        file_path = Path(path)
        try:
            raw = file_path.read_text(encoding="utf-8")
        except OSError as exc:
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"failed to read YAML {file_path}: {exc}") from exc
        return parse_yaml_string(raw, label=str(file_path))

    def preflight_check(self) -> dict[str, Any]:
        """Validates contract inventory, glob patterns, and ensures 100% resolution with zero illegal overlaps (CON-017)."""
        contracts_dir = self.root / "contracts"
        all_files = [p.relative_to(contracts_dir).as_posix() for p in contracts_dir.rglob("*") if p.is_file()]

        # Check all direct entries exist
        for cid, entry in self._entries.items():
            epath = contracts_dir / entry["path"]
            if not epath.is_file():
                raise SchemaError(
                    "ERR-SCHEMA-VALIDATION-FAILED", f"Contract {cid!r} points to non-existent file: {epath}"
                )

        # Check each family glob matches at least one file
        glob_matches: dict[str, list[str]] = {}
        for fam in self._families:
            pat = fam["glob"]
            matched = [f for f in all_files if matches_contract_family(f, pat)]
            if not matched:
                raise SchemaError(
                    "ERR-SCHEMA-VALIDATION-FAILED", f"Family glob {pat!r} did not match any file in {contracts_dir}"
                )
            glob_matches[pat] = matched

        # Check coverage and overlaps
        unindexed: list[str] = []
        overlaps: list[tuple[str, list[str]]] = []

        for f in all_files:
            matched_families = [fam["glob"] for fam in self._families if matches_contract_family(f, fam["glob"])]
            matched_entries = [k for k, v in self._entries.items() if v["path"] == f]

            if not matched_entries and not matched_families:
                unindexed.append(f)
            if len(matched_families) > 1:
                overlaps.append((f, matched_families))

        if unindexed:
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Unindexed files found in contracts/: {unindexed}")
        if overlaps:
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Overlapping family globs detected: {overlaps}")

        return {
            "total_files": len(all_files),
            "indexed_files": len(all_files) - len(unindexed),
            "family_globs": len(self._families),
            "direct_entries": len(self._entries),
            "status": "PASS",
        }

    def _load_path(self, path: Path, relative_path: str, label: str) -> Any:
        stat = path.stat() if path.is_file() else None
        if stat is None:
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"contract {label!r} not found at {path}")
        stamp = (stat.st_mtime_ns, stat.st_size)
        with self._lock:
            hit = self._cache.get(relative_path)
            if hit and hit[0] == stamp:
                return hit[1]
        data = self._read(path, label)
        problems = self._violations(relative_path, data)
        if problems:
            raise SchemaError(
                "ERR-SCHEMA-VALIDATION-FAILED", f"contract {label!r} does not match schema: " + "; ".join(problems)
            )
        with self._lock:
            self._cache[relative_path] = (stamp, data)
        return data

    def _read(self, path: Path, label: str) -> Any:
        try:
            with open(path, "r", encoding="utf-8") as f:
                if path.suffix.lower() == ".json":
                    return json.load(f)
                return yaml.load(f, Loader=_UniqueKeyLoader)
        except (OSError, ValueError, yaml.YAMLError) as e:
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"failed to parse {label} at {path}: {e}") from e

    def _violations(self, relative_path: str, data: Any) -> list[str]:
        schema_ref = self.schema_for(relative_path)
        return self.violations_against(schema_ref, data) if schema_ref else []

    def _validator_for(self, schema_ref: str, s_file: Path, fragment: str) -> Any:
        """The validator of a schema, built once per schema file version (it was rebuilt for every contract checked)."""
        stat = s_file.stat()
        stamp = (stat.st_mtime_ns, stat.st_size)
        with self._lock:
            hit = self._validators.get(schema_ref)
            if hit and hit[0] == stamp:
                return hit[1]
        with open(s_file, "r", encoding="utf-8") as f:
            schema_doc = json.load(f) if s_file.suffix.lower() == ".json" else yaml.load(f, Loader=_UniqueKeyLoader)
        target_schema = schema_doc
        if fragment:
            curr = schema_doc
            for p in [p for p in fragment.strip("/").split("/") if p]:
                curr = curr[p]
            target_schema = curr
            if "$defs" in schema_doc and "$defs" not in target_schema:
                target_schema = dict(target_schema)
                target_schema["$defs"] = schema_doc["$defs"]
        validator = jsonschema.Draft202012Validator(target_schema)
        with self._lock:
            self._validators[schema_ref] = (stamp, validator)
        return validator

    def violations_against(self, schema_ref: str, data: Any) -> list[str]:
        """Violations of ``data`` against a schema under contracts/ (``path`` or ``path#/fragment``)."""
        schema_path, _, fragment = schema_ref.partition("#")
        s_file = self.root / "contracts" / schema_path
        if not s_file.exists():
            return [f"schema file not found: {s_file}"]
        try:
            validator = self._validator_for(schema_ref, s_file, fragment)
            return [f"{'/'.join(str(p) for p in err.path)}: {err.message}" for err in validator.iter_errors(data)]
        except (ValueError, KeyError, TypeError, OSError, jsonschema.exceptions.SchemaError, Unresolvable) as e:
            return [f"schema validation error: {e}"]


__all__ = ["ContractRepository", "parse_yaml_string"]
