"""Stage 4 deterministic global DAG checks DTG-01..10 (split from stage4_verify)."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from architect_framework.application import ports as app_ports
from architect_framework.application.stages.repair_impact import iter_architecture_pages
from architect_framework.application.stages.stage2_allocation import clause_coverage_with_allocation, load_plan_allocation
from architect_framework.application.stages.stage3_page_links import collect_dag_duplicate_ids, scan_dag_page_links
from architect_framework.application.stages.stage4_attestations import find_contracts_root
from architect_framework.application.stages.stage4_citations import check_workspace_citations
from architect_framework.application.stages.stage4_cohere import (
    apply_cohere_rail_b_verdicts, cohere_candidate_pairs, evaluate_dp_cohere, load_dp_cohere_contract, load_ledger_cohere_tokens,
)
from architect_framework.application.stages.stage4_findings import dag_report_to_findings, read_page_heads
from architect_framework.application.stages.stage4_models import DagVerificationReport
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import SchemaError

if TYPE_CHECKING:
    from architect_framework.application.stages.stage4_verify import Stage4VerificationService

_SECTION_RE = re.compile(r"^##\s+([1-9]|10)\.\s+\S+")

# V4 DTG-08 near-duplicate constants (SPEC_14 S14.6, corpus_clone_engine.py).
SHINGLE_SIZE = 5
SHINGLE_JACCARD_THRESHOLD = 0.85
SHINGLE_MIN_WORDS = 30
MIN_SCOPE_TOKEN_CHARS = 4
_PAGE_SCOPE = "<PAGE_SCOPE>"
_ENTITY = "<ENTITY>"
_NUM = "<NUM>"
_SUBTOKEN_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")
_LINE_TOKEN_RE = re.compile(r"<ENTITY>|[A-Za-z0-9]+|[^\sA-Za-z0-9]")
_SCOPE_JOINERS = frozenset({"-", "/", "_", "."})
_FORMATTING_CHARS = frozenset({"`", "*", '"', "'"})
_LOG = logging.getLogger(__name__)


@dataclass
class _Scan:
    root: Path
    pages: list[Path]
    page_paths: set[str]
    plan_valid: bool = False
    planned_map: dict[str, Any] = field(default_factory=dict)
    broken_links: list[str] = field(default_factory=list)
    orphan_pages: list[str] = field(default_factory=list)
    stub_pages: list[str] = field(default_factory=list)
    spine_flaws: list[str] = field(default_factory=list)
    leak_flaws: list[str] = field(default_factory=list)
    id_flaws: list[str] = field(default_factory=list)
    violations: list[str] = field(default_factory=list)
    page_graph: dict[str, list[str]] = field(default_factory=dict)
    all_pages_text: list[str] = field(default_factory=list)
    page_content_by_path: dict[str, str] = field(default_factory=dict)
    plan_allocation: dict[str, Any] | None = None


def _scan_links(scan: _Scan, _p: Path, rel: str, content: str) -> None:
    scan_dag_page_links(scan.root, rel, content, scan.page_graph, scan.broken_links, scan.violations)


def _scan_page(scan: _Scan, p: Path) -> None:
    rel = p.relative_to(scan.root).as_posix()
    try:
        content = p.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        scan.stub_pages.append(rel)
        scan.violations.append(f"DTG-05 Unreadable architecture page: {rel} ({type(exc).__name__})")
        return
    scan.all_pages_text.append(content)
    scan.page_content_by_path[rel] = content
    lines = content.splitlines()
    if "{{EACH_" in content or "<PLACEHOLDER>" in content or len(lines) < 15:
        scan.stub_pages.append(rel)
        scan.violations.append(f"DTG-05 Stub page detected: {rel}")
    present_secs = {int(m.group(1)) for line in lines if (m := _SECTION_RE.match(line))}
    if present_secs != set(range(1, 11)):
        scan.spine_flaws.append(rel)
        scan.violations.append(f"DTG-10 Ten-section spine incomplete: {rel} has {len(present_secs)}/10 sections")
    _scan_links(scan, p, rel, content)
    if scan.plan_valid:
        node = scan.planned_map.get(rel)
        if not node or not (node.get("owner_skill") or node.get("owner_skill_id")):
            scan.violations.append(f"DTG-06 Generated page has no matching plan owner: {rel}")


def _find_cycles(scan: _Scan) -> list[list[str]]:
    cycles: list[list[str]] = []
    visited: dict[str, int] = {}

    def dfs_cycle(node: str, path: list[str]) -> None:
        visited[node] = 1
        path.append(node)
        for neighbor in scan.page_graph.get(node, []):
            if visited.get(neighbor, 0) == 0:
                dfs_cycle(neighbor, path)
            elif visited.get(neighbor) == 1:
                idx = path.index(neighbor)
                cycle = path[idx:] + [neighbor]
                cycles.append(cycle)
                scan.violations.append(f"DTG-02 Cycle detected: {' -> '.join(cycle)}")
        path.pop()
        visited[node] = 2

    for p_node in scan.page_paths:
        if visited.get(p_node, 0) == 0:
            dfs_cycle(p_node, [])
    return cycles


def _clause_coverage(
    scan: _Scan, clauses_list: list[dict[str, Any]], allocation: Mapping[str, Any] | None = None
) -> tuple[list[str], list[str]]:
    uncovered, no_evidence, violations = clause_coverage_with_allocation(
        scan.page_content_by_path, clauses_list, allocation, scan.planned_map
    )
    scan.violations.extend(violations)
    return uncovered, no_evidence


def split_subtokens(word: str) -> list[str]:
    """Split one identifier into lowercase sub-tokens (camelCase, PascalCase, digits)."""
    return [t.lower() for t in _SUBTOKEN_RE.findall(str(word or ""))]


@dataclass(frozen=True)
class PageScope:
    """Identity tokens of one page; they become <PAGE_SCOPE> during de-lexicalisation (SPEC_14 S14.6)."""

    rel_path: str
    artifact_id: str = ""
    title: str = ""
    owner: str = ""
    module: str = ""

    def vocabulary(self) -> frozenset[str]:
        stem = re.sub(r"\.[A-Za-z0-9]+$", "", self.rel_path.replace("\\", "/"))
        return frozenset(
            sub
            for src in (self.artifact_id, self.title, stem, self.owner, self.module)
            for word in re.findall(r"[A-Za-z0-9]+", str(src or ""))
            for sub in split_subtokens(word)
        )

    @classmethod
    def from_frontmatter(cls, rel_path: str, frontmatter: Mapping[str, Any] | None, **fallback: str) -> "PageScope":
        fm = frontmatter or {}
        mod_parts = dict.fromkeys(
            v.strip()
            for v in (fm.get("bounded_context"), fm.get("module"), fm.get("domain"), fm.get("context"), fallback.get("module"), fallback.get("domain"), fallback.get("context"))
            if isinstance(v, str) and v.strip()
        )
        return cls(
            rel_path=rel_path,
            artifact_id=str(fm.get("artifact_id") or fallback.get("artifact_id") or ""),
            title=str(fm.get("title") or fallback.get("title") or ""),
            owner=str(fm.get("owner") or fallback.get("owner") or ""),
            module=" ".join(mod_parts),
        )


class Delexicaliser:
    """Replace page-scope tokens, ledger entities and numbers in one line of text (SPEC_14 S14.6)."""

    def __init__(self, scope_vocab: frozenset[str], entity_re: re.Pattern[str] | None, min_scope_chars: int = MIN_SCOPE_TOKEN_CHARS) -> None:
        self.scope_vocab, self.entity_re, self.min_scope_chars = scope_vocab, entity_re, min_scope_chars

    def tokens(self, text: str) -> list[str]:
        src = self.entity_re.sub(f" {_ENTITY} ", text) if self.entity_re is not None else text
        units: list[tuple[str, str]] = []
        for tok in (m.group(0) for m in _LINE_TOKEN_RE.finditer(src)):
            if tok == _ENTITY:
                units.append(("w", _ENTITY))
            elif tok[0].isalnum():
                units.extend(("s", sub) if sub in self.scope_vocab else ("w", _NUM if sub.isdigit() else sub) for sub in split_subtokens(tok))
            elif tok not in _FORMATTING_CHARS:
                units.append(("p", tok))
        out: list[str] = []
        i = 0
        while i < len(units):
            kind, val = units[i]
            if kind != "s":
                out.append(val)
                i += 1
                continue
            run, j = [val], i + 1
            while j < len(units) and (units[j][0] == "s" or (units[j][0] == "p" and units[j][1] in _SCOPE_JOINERS and j + 1 < len(units) and units[j + 1][0] == "s")):
                if units[j][0] == "s":
                    run.append(units[j][1])
                j += 1
            out.extend([_PAGE_SCOPE] if any(len(t) >= self.min_scope_chars and not t.isdigit() for t in run) else (_NUM if t.isdigit() else t for t in run))
            i = j
        return out

    def line(self, text: str) -> str:
        return " ".join(self.tokens(text))


def _compile_entity_re(names: Iterable[str], min_chars: int = MIN_SCOPE_TOKEN_CHARS) -> re.Pattern[str] | None:
    parts = [
        r"[\s_\-/.]*".join(re.escape(w) for w in words)
        for name in sorted({str(n).strip() for n in names if len(str(n).strip()) >= min_chars}, key=len, reverse=True)
        if (words := re.findall(r"[A-Za-z0-9]+", name))
    ]
    return re.compile(r"(?<![A-Za-z0-9])(?:" + "|".join(parts) + r")(?![A-Za-z0-9])", re.IGNORECASE) if parts else None


def split_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """Strip YAML frontmatter block if valid dict frontmatter is present."""
    norm = text.replace("\r\n", "\n").replace("\r", "\n")
    if norm.startswith("---\n") and (end := norm.find("\n---", 4)) >= 0:
        try:
            fm = app_ports.get_yaml_parser().safe_load(norm[4:end])
        except app_ports.YamlParseError as exc:
            _LOG.warning("Ignoring unparseable YAML frontmatter in DTG-08: %s", exc)
            return {}, norm
        if isinstance(fm, dict):
            nl = norm.find("\n", end + 4)
            return fm, (norm[nl + 1 :] if nl >= 0 else "")
    return {}, norm


def load_ledger_entity_names(ledger_path: Path) -> list[str]:
    """Extract Stage 1 entity and context names from the canonical architecture ledger (SPEC_14 S14.6)."""
    if ledger_path.is_symlink() or getattr(ledger_path, "is_junction", lambda: False)() or (ledger_path.exists() and not ledger_path.is_file()):
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "Canonical ledger is unsafe or not a regular file")
    if not ledger_path.exists():
        return []
    try:
        ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Cannot read canonical ledger: {type(exc).__name__}") from exc
    if not isinstance(ledger, Mapping):
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "Canonical ledger must be a JSON object")
    names: set[str] = set()

    def _add(value: Any) -> None:
        val = value[0] if isinstance(value, (list, tuple)) and value else value
        if isinstance(val, Mapping):
            names.update(val[k].strip() for k in ("name", "entity_name", "table_name", "context_slug", "context", "title", "slug") if isinstance(val.get(k), str) and val[k].strip())
        elif isinstance(val, str) and val.strip():
            names.add(val.strip())

    for slug, prof in (ledger.get("modules") if isinstance(ledger.get("modules"), Mapping) else {}).items():
        _add(slug)
        if isinstance(prof, Mapping):
            for field_name in ("context_slug", "title", "name"):
                _add(prof.get(field_name))
            for item in (it for lk in ("entities", "tables", "states") for it in (prof.get(lk) or [])):
                _add(item)
    for item in (it for k in ("entities", "contexts", "bounded_contexts", "discovered_sql_tables", "tables", "discovered_state_machines") for it in (ledger.get(k) or [])):
        _add(item)
    from architect_framework.application.stages.stage4_cohere import COHERE_ENTITY_FACT_KINDS  # noqa: PLC0415

    for clause in (c for ck in ("clauses", "normative_clauses") for c in (ledger.get(ck) or []) if isinstance(c, Mapping)):
        _add(clause.get("context_slug"))
        if clause.get("kind") == "structural" and clause.get("fact_kind") in COHERE_ENTITY_FACT_KINDS:
            _add(clause.get("name"))
    return sorted(names)


def _strip_raw_frontmatter(text: str) -> str:
    norm = text.replace("\r\n", "\n").replace("\r", "\n")
    if norm.startswith("---\n") and (end := norm.find("\n---", 4)) >= 0:
        nl = norm.find("\n", end + 4)
        return norm[nl + 1 :] if nl >= 0 else ""
    return norm


def _template_strip_lines(svc: Stage4VerificationService, scan: _Scan) -> dict[str, frozenset[str]]:
    """Collect fixed (placeholder-free) lines per page from resolved output templates (SPEC_14 S14.6)."""
    contracts_root = find_contracts_root(svc.workspace_root)
    template_dirs = [base / sub / "_shared" / "assets" for base in (svc.workspace_root, contracts_root) for sub in ("exported_skills", "skills") if (base / sub / "_shared" / "assets").is_dir()]
    if not template_dirs:
        return {}
    fixed_by_template: dict[str, frozenset[str]] = {}
    strip_by_path: dict[str, frozenset[str]] = {}
    for rel, content in scan.page_content_by_path.items():
        fm, _ = split_frontmatter(content)
        node = scan.planned_map.get(rel) or {}
        tmpl_ref = str(node.get("template") or fm.get("template") or "")
        if not tmpl_ref and (pc := str(node.get("page_class") or fm.get("page_class") or "")):
            tmpl_ref = f"output-template-{pc.replace('_', '-')}.md"
        for prefix in ("_shared/assets/", "skills/_shared/assets/", "exported_skills/_shared/assets/"):
            if tmpl_ref.startswith(prefix):
                tmpl_ref = tmpl_ref[len(prefix) :]
                break
        if not tmpl_ref or ".." in Path(tmpl_ref).parts or Path(tmpl_ref).is_absolute() or "/" in tmpl_ref or "\\" in tmpl_ref:
            continue
        if tmpl_ref not in fixed_by_template:
            cand = next((d / tmpl_ref for d in template_dirs if (d / tmpl_ref).is_file() and not (d / tmpl_ref).is_symlink()), None)
            fixed_by_template[tmpl_ref] = frozenset(ln.strip() for ln in _strip_raw_frontmatter(cand.read_text(encoding="utf-8")).splitlines() if ln.strip() and "{{" not in ln) if cand else frozenset()
        if fixed_by_template[tmpl_ref]:
            strip_by_path[rel] = fixed_by_template[tmpl_ref]
    return strip_by_path


def near_duplicate_pairs(pages: Sequence[tuple[str, PageScope, str]], *, entity_names: Iterable[str] = (), strip_lines_by_path: Mapping[str, frozenset[str]] | None = None) -> list[tuple[str, str, float]]:
    """Return `(id_a, id_b, similarity)` for pages >= 30 words whose 5-word de-lexicalised shingles overlap >= 0.85."""
    entity_re = _compile_entity_re(entity_names, MIN_SCOPE_TOKEN_CHARS)
    seen: list[tuple[str, set[tuple[str, ...]]]] = []
    pairs: list[tuple[str, str, float]] = []
    strip_map = strip_lines_by_path or {}
    for page_id, scope, text in pages:
        _, body = split_frontmatter(text)
        fixed_lines = strip_map.get(page_id, frozenset())
        dl = Delexicaliser(scope.vocabulary(), entity_re, MIN_SCOPE_TOKEN_CHARS)
        words = " ".join(dl.line(ln) for ln in body.splitlines() if ln.strip() and ln.strip() not in fixed_lines).split()
        if sum(1 for tok in words if tok[0].isalnum() or tok in (_PAGE_SCOPE, _ENTITY, _NUM)) < SHINGLE_MIN_WORDS:
            continue
        shingles = {tuple(words[idx : idx + SHINGLE_SIZE]) for idx in range(len(words) - SHINGLE_SIZE + 1)}
        for other_id, other in seen:
            inter = len(shingles & other)
            union = len(shingles) + len(other) - inter
            if union and inter / union >= SHINGLE_JACCARD_THRESHOLD:
                pairs.append((other_id, page_id, round(inter / union, 4)))
                break
        seen.append((page_id, shingles))
    return pairs


def _find_clones(scan: _Scan, *, entity_names: Iterable[str] = (), strip_lines_by_path: Mapping[str, frozenset[str]] | None = None) -> list[tuple[str, str, float]]:
    # DTG-08 uses v4 near-duplicate 5-word de-lexicalised shingles (SPEC_14 S14.6).
    entries: list[tuple[str, PageScope, str]] = []
    for rel in sorted(scan.page_content_by_path):
        content = scan.page_content_by_path[rel]
        fm, _ = split_frontmatter(content)
        node = scan.planned_map.get(rel) or {}
        scope_mod = " ".join(dict.fromkeys(v.strip() for v in (node.get("bounded_context"), node.get("module"), node.get("context"), node.get("domain")) if isinstance(v, str) and v.strip()))
        owner_fb = str(node.get("owner_skill") or node.get("owner_skill_id") or "")
        entries.append((rel, PageScope.from_frontmatter(rel, fm, module=scope_mod, owner=owner_fb), content))
    clones = near_duplicate_pairs(entries, entity_names=entity_names, strip_lines_by_path=strip_lines_by_path)
    for other_rel, rel, score in clones:
        scan.violations.append(f"DTG-08 Near-duplicate pages detected: {other_rel} and {rel} (score {score})")
    return clones


def _checks(scan: _Scan, f: dict[str, Any]) -> dict[str, dict[str, Any]]:
    pages = scan.pages
    return {
        "DTG-01_no_orphans": {"passed": not scan.orphan_pages and not f["missing_planned"], "orphan_count": len(scan.orphan_pages), "missing_planned_count": len(f["missing_planned"])},
        "DTG-02_no_cycles": {"passed": len(f["cycles"]) == 0, "cycles": f["cycles"]},
        "DTG-03_no_broken_links": {"passed": len(scan.broken_links) == 0, "count": len(scan.broken_links)},
        "DTG-04_clauses_covered": {"passed": f["ledger_valid"] and f["allocation_valid"] and not f["uncovered"] and not f["no_evidence"], "ledger_valid": f["ledger_valid"], "allocation_valid": f["allocation_valid"], "uncovered_count": len(f["uncovered"]), "pages_without_source_evidence": f["no_evidence"]},
        "DTG-05_no_stubs": {"passed": bool(pages) and len(scan.stub_pages) == 0, "count": len(scan.stub_pages), "page_count": len(pages)},
        "DTG-06_valid_ownership": {"passed": scan.plan_valid and len(f["invalid_ownership"]) == 0 and not scan.id_flaws, "plan_approved_and_signed": scan.plan_valid, "invalid_count": len(f["invalid_ownership"]), "duplicate_id_count": len(scan.id_flaws)},
        "DTG-07_no_source_drift": {"passed": f["snapshot_valid"], "evidence": f["snapshot_reason"]},
        "DTG-08_no_clones": {"passed": len(f["clones"]) == 0 and not f["clone_ledger_error"], "count": len(f["clones"]), "pairs": [{"pages": [a, b], "score": score} for a, b, score in f["clones"]]},
        "DTG-09_no_reference_leaks": {"passed": len(scan.leak_flaws) == 0, "count": len(scan.leak_flaws)},
        "DTG-10_ten_section_spine": {"passed": len(scan.spine_flaws) == 0, "count": len(scan.spine_flaws)},
    }


def _open_scan(svc: Stage4VerificationService) -> tuple[_Scan, list[str]]:
    root = svc.workspace_root
    pages = iter_architecture_pages(root)
    page_paths = {p.relative_to(root).as_posix() for p in pages}
    scan = _Scan(root=root, pages=pages, page_paths=page_paths, page_graph={rel: [] for rel in page_paths})
    plan_valid, preview, plan_reason = svc._verify_tree_approval()
    planned_nodes = preview.get("nodes", []) if isinstance(preview, dict) else []
    scan.planned_map = {str(n.get("path", "")).replace("\\", "/"): n for n in planned_nodes if isinstance(n, dict)}
    scan.plan_allocation = preview.get("plan_allocation") if isinstance(preview, dict) and isinstance(preview.get("plan_allocation"), dict) else None
    scan.plan_valid = plan_valid
    if not plan_valid:
        scan.violations.append(f"DTG-06 Invalid or unapproved tree evidence: {plan_reason}")
    planned_set = set(scan.planned_map)
    missing_planned = sorted(planned_set - page_paths) if plan_valid else []
    if missing_planned:
        scan.violations.append(f"DTG-01 Planned pages missing from architecture tree: {len(missing_planned)}")
    for rel in sorted(page_paths):
        if rel not in planned_set:
            scan.orphan_pages.append(rel)
            scan.violations.append(f"DTG-01 Orphan page detected: {rel}")
    return scan, missing_planned


def verify_dag(
    svc: Stage4VerificationService, *, include_cohere: bool = False, cohere_transport: Any = None
) -> DagVerificationReport:
    """Fail-closed verification of graph, signed plan, source snapshot and ledger."""
    scan, missing_planned = _open_scan(svc)
    for p in scan.pages:
        _scan_page(scan, p)
    cycles = _find_cycles(scan)
    ledger_valid, clauses_list, ledger_reason = svc._verify_canonical_ledger()
    allocation_valid = True
    disk_allocation: dict[str, Any] | None = None
    try:
        disk_allocation = load_plan_allocation(svc.workspace_root)
    except SchemaError as exc:
        allocation_valid = False
        scan.violations.append(f"DTG-04 {exc.message}")
    if allocation_valid and disk_allocation is not None and scan.plan_allocation is not None and disk_allocation != scan.plan_allocation:
        allocation_valid = False
        scan.violations.append("DTG-04 plan_allocation on disk diverges from approved tree preview")
    effective_alloc = disk_allocation if disk_allocation is not None else scan.plan_allocation
    uncovered: list[str] = []
    no_evidence: list[str] = []
    if ledger_valid and allocation_valid:
        uncovered, no_evidence = _clause_coverage(scan, clauses_list, effective_alloc)
    elif not ledger_valid:
        scan.violations.append(f"DTG-04 Canonical ledger invalid: {ledger_reason}")
    if uncovered:
        scan.violations.append(f"DTG-04 Uncovered source clauses in architecture pages: {len(uncovered)}")
    ledger_path = layout_for(svc.workspace_root).path("canonical_ledger")
    clone_ledger_error = False
    try:
        entity_names = load_ledger_entity_names(ledger_path)
    except SchemaError as exc:
        entity_names = []
        clone_ledger_error = True
        scan.violations.append(f"DTG-08 {exc.message}")
    strip_lines = _template_strip_lines(svc, scan)
    clones = _find_clones(scan, entity_names=entity_names, strip_lines_by_path=strip_lines)
    try:
        for cf in check_workspace_citations(svc.workspace_root, scan.page_content_by_path, planned_pages=scan.planned_map):
            scan.leak_flaws.append(f"{cf.page}:{cf.line}: {cf.code} {cf.message}")
            scan.violations.append(f"DTG-09 [{cf.code}] {cf.page}:{cf.line}: {cf.message}")
    except SchemaError as exc:
        scan.leak_flaws.append(exc.message)
        scan.violations.append(f"DTG-09 {exc.message}")
    snapshot_valid, snapshot_reason = svc._verify_source_snapshot()
    if not snapshot_valid:
        scan.violations.append(f"DTG-07 Source snapshot invalid: {snapshot_reason}")
    planned = scan.planned_map
    invalid_ownership = [
        rel for rel in scan.page_paths
        if scan.plan_valid and (rel not in planned or not (planned[rel].get("owner_skill") or planned[rel].get("owner_skill_id")))
    ]
    if not scan.pages:
        scan.violations.append("DTG-05 Architecture tree contains no pages")
    scan.id_flaws = collect_dag_duplicate_ids(svc.workspace_root, scan.page_content_by_path, scan.planned_map)
    scan.violations.extend(scan.id_flaws)
    checks = _checks(scan, {
        "missing_planned": missing_planned, "cycles": cycles, "ledger_valid": ledger_valid,
        "allocation_valid": allocation_valid, "uncovered": uncovered, "no_evidence": no_evidence,
        "invalid_ownership": invalid_ownership, "snapshot_valid": snapshot_valid,
        "snapshot_reason": snapshot_reason, "clones": clones, "clone_ledger_error": clone_ledger_error,
    })
    if include_cohere or cohere_transport is not None:
        cohere_res = evaluate_dp_cohere(
            svc.workspace_root, pages_by_path=scan.page_content_by_path, contracts_repo=svc.contracts_repo,
            jev_gateway=svc.gateway, batch_transport=cohere_transport,
        )
        scan.violations.extend(f"DP-COHERE {f['message']}" for f in cohere_res["findings"])
        checks["DP-COHERE_coherence"] = {
            "passed": not cohere_res["findings"], "drift_count": cohere_res["counts"]["drift"],
            "pair_count": cohere_res["counts"]["candidate_pairs"], "rail_b_escalated": cohere_res["counts"]["rail_b_escalated"],
            "findings": cohere_res["findings"],
        }
    heads = read_page_heads(svc.workspace_root, sorted(scan.page_paths)) if scan.violations else {}
    return DagVerificationReport(
        status="PASS" if all(c["passed"] for c in checks.values()) else "FAIL",
        checks=checks, total_pages=len(scan.pages), broken_links=scan.broken_links,
        orphan_pages=scan.orphan_pages, stub_pages=scan.stub_pages, violations=scan.violations,
        findings=dag_report_to_findings(scan.violations, heads=heads),
    )


__all__ = [
    "MIN_SCOPE_TOKEN_CHARS", "SHINGLE_JACCARD_THRESHOLD", "SHINGLE_MIN_WORDS", "SHINGLE_SIZE",
    "Delexicaliser", "PageScope", "apply_cohere_rail_b_verdicts", "cohere_candidate_pairs",
    "evaluate_dp_cohere", "load_dp_cohere_contract", "load_ledger_cohere_tokens",
    "load_ledger_entity_names", "near_duplicate_pairs", "split_frontmatter", "split_subtokens", "verify_dag",
]
