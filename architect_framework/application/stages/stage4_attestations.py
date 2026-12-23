"""Stage 4 signed-evidence checks: tree approval, source snapshot, canonical ledger (split from stage4_verify).

Each function takes the verification service and returns the same ``(ok, payload, reason)`` tuples the service
methods always returned; no check was changed by the split.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

from architect_framework.domain.identity import canonical_json
from architect_framework.application.kernel.path_guard import PathGuard
from architect_framework.application.stages.plan_approval import approval_error
from architect_framework.application.stages.stage1_anchors import anchor_rehashes
from architect_framework.domain.errors import SecurityError, TamperError
from architect_framework.domain.utils.source_encoding import decode_source_bytes, split_normalized_lines

if TYPE_CHECKING:
    from architect_framework.application.stages.stage4_verify import Stage4VerificationService


def find_contracts_root(workspace_root: Path) -> Path:
    if (workspace_root / "contracts" / "index.yml").exists():
        return workspace_root
    cwd = Path.cwd().resolve()
    if (cwd / "contracts" / "index.yml").exists():
        return cwd
    for parent in list(workspace_root.parents) + list(cwd.parents) + list(Path(__file__).resolve().parents):
        if (parent / "contracts" / "index.yml").exists():
            return parent
    return workspace_root


def _tree_nodes_error(workspace_root: Path, nodes: list[Any]) -> str | None:
    seen: set[str] = set()
    for node in nodes:
        if not isinstance(node, dict):
            return "tree preview contains a non-object node"
        rel = node.get("path")
        owner = node.get("owner_skill") or node.get("owner_skill_id")
        from architect_framework.application.workspace_layout import default_document_prefix, is_document_page  # noqa: PLC0415

        if not isinstance(rel, str) or not rel.startswith(default_document_prefix()) or not is_document_page(rel):
            return f"tree preview contains an invalid path: {rel!r}"
        try:
            PathGuard.assert_within_root(workspace_root / rel, workspace_root)
        except SecurityError:
            return f"tree preview path escapes workspace: {rel!r}"
        normalized = Path(rel).as_posix()
        if normalized in seen:
            return f"tree preview contains duplicate path: {normalized}"
        seen.add(normalized)
        if not isinstance(owner, str) or not owner.strip():
            return f"tree preview node has no owner_skill: {normalized}"
    return None


def _tree_approval_error(svc: Stage4VerificationService, data: dict[str, Any]) -> str | None:
    # The approval is the person's recorded `approve` answer for exactly this plan digest (plan_approval, P02-12).
    refusal = approval_error(svc.workspace_root, data)
    if refusal is not None:
        return f"tree approval is not valid: {refusal}"
    signature = data.get("approval_signature")
    if not isinstance(signature, str) or not signature:
        return "tree approval signature is missing"
    payload = dict(data)
    payload.pop("approval_signature", None)
    if not svc._key_was_active_at_construction:
        return "tree approval key is unavailable in this process"
    try:
        svc.key_provider.verify(canonical_json(payload), signature)
    except (TamperError, TypeError):
        return "tree approval signature is invalid"
    return None


def verify_tree_preview(svc: Stage4VerificationService) -> tuple[bool, dict[str, Any], str]:
    path = svc.aaf_dir / "tree-preview.json"
    if not path.is_file() or path.is_symlink():
        return False, {}, "tree-preview.json is missing or unsafe"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return False, {}, f"tree-preview.json is malformed: {type(exc).__name__}"
    if not isinstance(data, dict) or not isinstance(data.get("nodes"), list):
        return False, {}, "tree preview must contain an object with a nodes array"
    nodes = data["nodes"]
    if not nodes or data.get("node_count") != len(nodes):
        return False, {}, "tree preview node_count does not match a non-empty nodes array"
    error = _tree_nodes_error(svc.workspace_root, nodes)
    if error is not None:
        return False, {}, error
    error = _tree_approval_error(svc, data)
    if error is not None:
        return False, data, error
    return True, data, "verified"


def _snapshot_sources_error(workspace_root: Path, sources: list[Any]) -> tuple[str | None, str]:
    digest = hashlib.sha256()
    seen: set[str] = set()
    for source in sources:
        if not isinstance(source, dict):
            return "source snapshot contains a malformed record", ""
        rel = source.get("rel_path")
        expected_hash = source.get("sha256")
        if not isinstance(rel, str) or not rel or not isinstance(expected_hash, str):
            return "source snapshot record lacks rel_path or sha256", ""
        if rel in seen:
            return f"source snapshot contains duplicate source: {rel}", ""
        seen.add(rel)
        try:
            target = PathGuard.assert_within_root(workspace_root / rel, workspace_root)
        except SecurityError:
            return f"source snapshot path escapes workspace: {rel}", ""
        if target.is_symlink() or not target.is_file():
            return f"source snapshot source is missing or unsafe: {rel}", ""
        raw = target.read_bytes()
        actual_hash = hashlib.sha256(raw).hexdigest()
        if actual_hash != expected_hash or len(raw) != source.get("size_bytes"):
            return f"source content drift detected: {rel}", ""
        digest.update(rel.encode("utf-8"))
        digest.update(actual_hash.encode("utf-8"))
    return None, digest.hexdigest()


def verify_source_snapshot(svc: Stage4VerificationService) -> tuple[bool, str]:
    path = svc.aaf_dir / "source-snapshot.json"
    if not path.is_file() or path.is_symlink():
        return False, "source-snapshot.json is missing or unsafe"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return False, f"source-snapshot.json is malformed: {type(exc).__name__}"
    if not isinstance(data, dict) or data.get("schema_version") != "aaf-source-snapshot/v2":
        return False, "source snapshot schema is missing or unsupported"
    sources = data.get("sources")
    if not isinstance(sources, list) or not sources or data.get("source_count") != len(sources):
        return False, "source snapshot must contain a non-empty, accurately counted sources array"
    if not svc._key_was_active_at_construction:
        return False, "source snapshot signing key is unavailable in this process"
    error, snapshot_digest = _snapshot_sources_error(svc.workspace_root, sources)
    if error is not None:
        return False, error
    if snapshot_digest != data.get("snapshot_sha256"):
        return False, "source snapshot aggregate digest does not match the enumerated sources"
    signed_payload = dict(data)
    signature = signed_payload.pop("snapshot_signature", None)
    if not isinstance(signature, str) or not signature:
        return False, "source snapshot signature is missing"
    try:
        svc.key_provider.verify(canonical_json(signed_payload), signature)
    except (TamperError, TypeError):
        return False, "source snapshot signature is invalid"
    return True, "verified"


def _ledger_header(svc: Stage4VerificationService) -> tuple[dict[str, Any] | None, str]:
    path = svc.aaf_dir / "canonical-architecture-ledger.json"
    if not path.is_file() or path.is_symlink():
        return None, "canonical-architecture-ledger.json is missing or unsafe"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, f"canonical architecture ledger is malformed: {type(exc).__name__}"
    if not isinstance(data, dict) or data.get("schema_version") != "aaf-canonical-ledger/v1":
        return None, "canonical ledger schema is missing or unsupported"
    signature = data.get("ledger_signature")
    unsigned = dict(data)
    unsigned.pop("ledger_signature", None)
    unsigned.pop("ledger_sha256", None)
    actual_digest = hashlib.sha256(canonical_json(unsigned).encode("utf-8")).hexdigest()
    if data.get("ledger_sha256") != actual_digest or not isinstance(signature, str) or not signature:
        return None, "canonical ledger digest or signature is missing/invalid"
    if not svc._key_was_active_at_construction:
        return None, "canonical ledger signing key is unavailable in this process"
    try:
        svc.key_provider.verify(f"aaf-canonical-ledger/v1|{actual_digest}", signature)
    except (TamperError, TypeError):
        return None, "canonical ledger signature is invalid"
    clauses = data.get("clauses") or data.get("normative_clauses") or []
    if not isinstance(clauses, list) or not clauses or any(not isinstance(c, dict) for c in clauses):
        return None, "canonical ledger must contain non-empty source-backed clauses"
    return data, ""


def _load_source_units(svc: Stage4VerificationService) -> tuple[list[Any], dict[str, Any], str]:
    units_path = svc.aaf_dir / "source-units.json"
    if not units_path.is_file() or units_path.is_symlink():
        return [], {}, "source-units.json is missing or unsafe"
    try:
        raw_units = json.loads(units_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [], {}, f"source-units.json is malformed: {type(exc).__name__}"
    if isinstance(raw_units, dict):
        raw_units = raw_units.get("units")
    if not isinstance(raw_units, list) or not raw_units:
        return [], {}, "source-units.json must contain non-empty source units"
    snapshot_path = svc.aaf_dir / "source-snapshot.json"
    try:
        snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
        snapshot_sources = snapshot.get("sources", [])
    except (OSError, ValueError, AttributeError) as exc:
        return [], {}, f"cannot read source snapshot for harvest anchoring: {type(exc).__name__}"
    source_index = {
        item.get("rel_path"): item
        for item in snapshot_sources
        if isinstance(item, dict) and isinstance(item.get("rel_path"), str)
    }
    return raw_units, source_index, ""


def _source_unit_error(workspace_root: Path, unit: dict[str, Any], source_index: dict[str, Any]) -> str | None:
    uid = unit.get("unit_id")
    rel = unit.get("source_path")
    start = unit.get("line_start")
    end = unit.get("line_end")
    if not isinstance(rel, str) or not rel:
        return f"source unit {uid} has no source path"
    rel_path = PurePosixPath(rel)
    if rel_path.is_absolute() or ".." in rel_path.parts or "\\" in rel:
        return f"source unit {uid} has an unsafe source path"
    source_record = source_index.get(rel)
    if not source_record:
        return f"source unit {uid} points outside the Stage 0 source snapshot"
    if not isinstance(start, int) or not isinstance(end, int) or start < 1 or end < start:
        return f"source unit {uid} has invalid line coordinates"
    try:
        source_path = PathGuard.assert_within_root(workspace_root / rel, workspace_root)
    except SecurityError:
        return f"source unit {uid} escapes the workspace"
    if source_path.is_symlink() or not source_path.is_file():
        return f"source unit {uid} source is missing or unsafe"
    try:
        source_bytes = source_path.read_bytes()
    except OSError as exc:
        return f"source unit {uid} source cannot be read: {type(exc).__name__}"
    decoded = decode_source_bytes(source_bytes)
    if decoded.raw_sha256 != source_record.get("sha256") or decoded.size_bytes != source_record.get("size_bytes"):
        return f"source unit {uid} source bytes differ from the signed Stage 0 snapshot"
    if not decoded.ok or decoded.text is None:
        return f"source unit {uid} source cannot be decoded: {decoded.reason}"
    lines = split_normalized_lines(decoded.text)
    if end > len(lines):
        return f"source unit {uid} line range exceeds its source file"
    reconstructed = "\n".join(lines[start - 1 : end]).strip()
    recorded_content = unit.get("content")
    recorded_digest = unit.get("digest")
    if not isinstance(recorded_content, str) or reconstructed != recorded_content:
        return f"source unit {uid} content is not an exact source-line reconstruction"
    actual_unit_digest = hashlib.sha256(reconstructed.encode("utf-8")).hexdigest()
    if not isinstance(recorded_digest, str) or actual_unit_digest != recorded_digest:
        return f"source unit {uid} digest does not match its source lines"
    return None


def _unit_index(workspace_root: Path, raw_units: list[Any], source_index: dict[str, Any]) -> tuple[dict[str, Any], str]:
    index: dict[str, dict[str, Any]] = {}
    for unit in raw_units:
        if not isinstance(unit, dict):
            return {}, "source-units.json contains a non-object unit"
        uid = unit.get("unit_id")
        if not isinstance(uid, str) or not uid or uid in index:
            return {}, "source-unit IDs must be non-empty and unique"
        error = _source_unit_error(workspace_root, unit, source_index)
        if error is not None:
            return {}, error
        index[uid] = unit
    return index, ""


def _clause_anchor_error(clauses: list[dict[str, Any]], unit_index: dict[str, Any]) -> str | None:
    for clause in clauses:
        clause_id = clause.get("clause_id")
        summary = clause.get("summary")
        ids = clause.get("source_unit_ids")
        if not isinstance(clause_id, str) or not clause_id or not isinstance(summary, str) or not summary.strip():
            return "canonical ledger contains a malformed clause identity or summary"
        if not isinstance(ids, list) or not ids:
            return f"clause {clause_id} has no source-unit anchor"
        anchored = False
        for uid in ids:
            unit = unit_index.get(uid)
            if unit is None:
                return f"clause {clause_id} references unknown source unit {uid!r}"
            if summary.strip() in str(unit.get("content", "")):
                anchored = True
        if not anchored:
            return f"clause {clause_id} summary is not contained in any anchored source unit"
    return None


def _rehash_error(workspace_root: Path, data: dict[str, Any], clauses: list[dict[str, Any]]) -> str | None:
    modules = data.get("modules") or {}
    if not isinstance(modules, dict):
        return "canonical ledger modules are malformed"
    for name, module in modules.items():
        anchors = module.get("anchors") if isinstance(module, dict) else None
        if not isinstance(anchors, list) or not anchors:
            return f"module {name} has no source anchor"
        if not all(anchor_rehashes(workspace_root, a) for a in anchors):
            return f"module {name} anchor does not re-hash against its source file"
    for clause in clauses:
        anchors = clause.get("anchors")
        if not isinstance(anchors, list) or not anchors:
            return f"clause {clause.get('clause_id')} has no line-range anchor"
        if not all(anchor_rehashes(workspace_root, a) for a in anchors):
            return f"clause {clause.get('clause_id')} anchor does not re-hash against its source file"
    return None


def verify_canonical_ledger(svc: Stage4VerificationService) -> tuple[bool, list[dict[str, Any]], str]:
    data, reason = _ledger_header(svc)
    if data is None:
        return False, [], reason
    clauses = data.get("clauses") or data.get("normative_clauses") or []
    # Independently reconstruct every harvested source unit from the Stage 0 snapshot. A signed ledger
    # alone is insufficient if its clause anchors refer to fabricated, stale, empty, or edited units.
    raw_units, source_index, reason = _load_source_units(svc)
    if reason:
        return False, [], reason
    unit_index, reason = _unit_index(svc.workspace_root, raw_units, source_index)
    if reason:
        return False, [], reason
    error = _clause_anchor_error(clauses, unit_index) or _rehash_error(svc.workspace_root, data, clauses)
    if error is not None:
        return False, [], error
    return True, clauses, "verified"
