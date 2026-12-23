"""Stage 4 review evidence-quote verification and anti-rubber-stamp checks (SPEC_09 S09.7, SPEC_04 S04.1).

Ports v4 ``sdd_core/review.py`` (``verify_evidence`` / ``verify_review``) and
``application/kernel/jev_packet_verifier.py`` (``RS-00``, ``RS-05``, ``P12``, ``P13``).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
import math
from pathlib import Path
from typing import Any

from architect_framework.application.stages.stage0_evidence import verify_evidence_quotes
from architect_framework.domain.errors import SchemaError
from architect_framework.domain.utils.source_encoding import normalize_line_endings

_PATH_KEYS = ("doc_path", "path", "source_path", "target_page")


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _has_alnum(text: str) -> bool:
    return bool(text.strip()) and any(ch.isalnum() for ch in text)


def verify_evidence(
    workspace_root: Path | str,
    evidence: Mapping[str, Any],
    *,
    packet: Mapping[str, Any] | None = None,
    goal: str = "",
    default_doc_path: str = "",
) -> None:
    """Verify one evidence quote against a packet document span or workspace file; raises SchemaError on failure."""
    if not isinstance(evidence, Mapping):
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "Evidence entry must be a mapping.")
    if packet is not None and "artifact_id" in evidence:
        docs = packet.get("documents") or ()
        lookup = {
            (d.get("artifact_id"), d.get("revision")): (d.get("text"), d.get("offset", 0))
            for d in docs
            if isinstance(d, Mapping)
        }
        key = (evidence.get("artifact_id"), evidence.get("revision"))
        text, offset = lookup.get(key) or (None, 0)
        raw_quote = evidence.get("quote")
        start, end = evidence.get("start"), evidence.get("end")
        if (
            not isinstance(text, str)
            or not isinstance(raw_quote, str)
            or not _is_int(start)
            or not _is_int(end)
            or not _is_int(offset)
        ):
            raise SchemaError(
                "ERR-SCHEMA-VALIDATION-FAILED",
                f"Invalid quote/span/revision for {evidence.get('artifact_id')!r}.",
            )
        norm_text = normalize_line_endings(text)
        norm_quote = normalize_line_endings(raw_quote)
        adj_start, adj_end = start - offset, end - offset
        if not _has_alnum(norm_quote) or not (0 <= adj_start < adj_end <= len(norm_text)):
            raise SchemaError(
                "ERR-SCHEMA-VALIDATION-FAILED",
                f"Invalid quote/span/revision for {evidence.get('artifact_id')!r}.",
            )
        if norm_text[adj_start:adj_end] != norm_quote:
            raise SchemaError(
                "ERR-SCHEMA-VALIDATION-FAILED",
                f"Invalid quote/span/revision for {evidence.get('artifact_id')!r}.",
            )
        return

    problems, _ = verify_evidence_quotes(
        Path(workspace_root).resolve(),
        [evidence],
        goal=goal,
        default_doc_path=default_doc_path,
        path_keys=_PATH_KEYS,
        require_non_empty=True,
    )
    if problems:
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "; ".join(problems))


def _invalid_result(problems: list[str], **extra: Any) -> dict[str, Any]:
    return {"valid": False, "status": "INVALID", "verdict": "INVALID", "problems": problems, **extra}


def _check_author(payload: Mapping[str, Any], author_agent: str, problems: list[str]) -> None:
    if not author_agent:
        return
    for key in ("agent_id", "reviewer"):
        val = payload.get(key)
        if isinstance(val, str) and val.strip().casefold() == author_agent.strip().casefold():
            problems.append(f"reviewer {val!r} cannot be the author of the subject")


def _extract_sequence(
    mapping: Mapping[str, Any], key: str, problems: list[str], error_msg: str
) -> list[Any] | None:
    raw = mapping.get(key)
    if raw is None:
        return []
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes, bytearray, Mapping)):
        problems.append(error_msg)
        return None
    return list(raw)


def _verify_packet_review(
    root: Path, payload: Mapping[str, Any], packet: Mapping[str, Any], *, author_agent: str, goal: str
) -> dict[str, Any]:
    problems: list[str] = []
    _check_author(payload, author_agent, problems)
    if payload.get("packet_digest") != packet.get("packet_digest"):
        problems.append("PACKET_MISMATCH: verdict packet_digest does not match packet")
    if payload.get("completion") != "complete":
        problems.append("JUDGE_INCOMPLETE: review did not complete")
    expected = {o["id"] for o in packet.get("obligations") or () if isinstance(o, Mapping) and "id" in o}
    if not expected:
        problems.append("OBLIGATIONS_EMPTY: packet must declare at least one obligation")
    coverage = payload.get("coverage")
    if not isinstance(coverage, list):
        return _invalid_result(problems + ["COVERAGE_INCOMPLETE: missing coverage list"], coverage=[], findings=[])
    cov_ids = [c.get("obligation_id") for c in coverage if isinstance(c, Mapping)]
    if len(coverage) != len(expected) or set(cov_ids) != expected:
        problems.append("COVERAGE_INCOMPLETE: every obligation requires exactly one result")
    docs = [d for d in (packet.get("documents") or ()) if isinstance(d, Mapping)]
    available = {d.get("artifact_id") for d in docs}
    current_pairs = {(d.get("artifact_id"), d.get("revision")) for d in docs if d.get("side") in {"candidate", "both"}}
    req_ids = set(packet.get("required_evidence_ids") or ())
    req_base = {tuple(p) for p in (packet.get("required_baseline_pairs") or ())}
    for entry in coverage:
        if not isinstance(entry, Mapping):
            problems.append("COVERAGE_INCOMPLETE: coverage entry must be a mapping")
            continue
        oid = entry.get("obligation_id")
        status = entry.get("status")
        if status not in ("pass", "fail"):
            problems.append(f"COVERAGE_STATUS_INVALID: {oid} has invalid status {status!r}")
        ev_list = _extract_sequence(
            entry, "evidence", problems, f"EVIDENCE_INVALID: coverage evidence for {oid} must be a list"
        )
        if ev_list is None:
            ev_list = []
        for ev in ev_list:
            try:
                verify_evidence(root, ev, packet=packet, goal=goal)
            except SchemaError as exc:
                problems.append(exc.message)
        if status == "pass":
            if not ev_list:
                problems.append(f"PASS_WITHOUT_EVIDENCE: {oid}")
            witnessed = {
                e.get("artifact_id")
                for e in ev_list
                if isinstance(e, Mapping) and (e.get("artifact_id"), e.get("revision")) in current_pairs
            }
            if not req_ids <= witnessed:
                problems.append(f"PASS_WITHOUT_EVIDENCE: {oid}")
            cited_pairs = {(e.get("artifact_id"), e.get("revision")) for e in ev_list if isinstance(e, Mapping)}
            if not req_base <= cited_pairs:
                problems.append("BASELINE_EVIDENCE_REQUIRED: cite the previous accepted guarantee")
    findings = payload.get("findings")
    if not isinstance(findings, list):
        return _invalid_result(problems + ["FINDINGS_INVALID: findings must be a list"], coverage=[], findings=[])
    blocking_by_obl: set[Any] = set()
    for finding in findings:
        if not isinstance(finding, Mapping):
            problems.append("FINDING_INVALID: finding entry must be a mapping")
            continue
        oid = finding.get("obligation_id")
        raw_inspected = _extract_sequence(
            finding, "inspected_ids", problems, f"FINDING_INVALID: inspected_ids for {oid} must be a list"
        )
        if raw_inspected is not None and any(not isinstance(item, str) for item in raw_inspected):
            problems.append(f"FINDING_INVALID: inspected_ids for {oid} must contain string artifact ids")
            inspected: set[str] = set()
        else:
            inspected = set(raw_inspected or ())
        if oid not in expected or not inspected <= available:
            problems.append(f"FINDING_OUT_OF_SCOPE: {oid}")
        f_ev = _extract_sequence(
            finding, "evidence", problems, f"EVIDENCE_INVALID: finding evidence for {oid} must be a list"
        )
        if f_ev is None:
            f_ev = []
        elif not f_ev:
            problems.append("EVIDENCE_INVALID: finding must cite its evidence")
        for ev in f_ev:
            try:
                verify_evidence(root, ev, packet=packet, goal=goal)
            except SchemaError as exc:
                problems.append(exc.message)
        if finding.get("kind") == "contradiction":
            spans = {
                (e.get("artifact_id"), e.get("revision"), e.get("start"), e.get("end"))
                for e in f_ev
                if isinstance(e, Mapping)
            }
            if len(spans) < 2:
                problems.append(f"CONTRADICTION_ONE_SIDED: {oid}")
        if finding.get("kind") == "missing" and not req_ids <= inspected:
            problems.append(f"MISSING_SEARCH_SCOPE: {oid}")
        if finding.get("severity") in {"blocker", "major"}:
            blocking_by_obl.add(oid)
    for entry in coverage:
        if not isinstance(entry, Mapping):
            continue
        oid = entry.get("obligation_id")
        if entry.get("status") == "pass" and oid in blocking_by_obl:
            problems.append(f"VERDICT_CONFLICT: pass coverage for {oid} has blocking finding")
        if entry.get("status") == "fail" and oid not in blocking_by_obl:
            problems.append(f"FAIL_WITHOUT_FINDING: {oid}")
    if problems:
        return _invalid_result(problems, coverage=[], findings=[])
    verdict = "FAIL" if any(c.get("status") == "fail" for c in coverage if isinstance(c, Mapping)) else "PASS"
    return {"valid": True, "status": "VALID", "verdict": verdict, "problems": [], "coverage": coverage, "findings": findings}


def _verify_rail_b_verdicts(
    root: Path,
    payload: Mapping[str, Any],
    *,
    dp_id: str | None,
    min_confidence: float,
    author_agent: str,
    goal: str,
) -> dict[str, Any]:
    problems: list[str] = []
    _check_author(payload, author_agent, problems)
    verdicts = payload.get("verdicts")
    if not isinstance(verdicts, Mapping) or not verdicts:
        return _invalid_result(problems + ["verdicts mapping must be non-empty"])
    if dp_id is not None and payload.get("dp_id") not in (None, dp_id):
        problems.append(f"verdict dp_id {payload.get('dp_id')!r} does not match {dp_id!r}")
    keys = [dp_id] if dp_id is not None else list(verdicts)
    last_choice = ""
    for key in keys:
        entry = verdicts.get(key)
        if not isinstance(entry, Mapping):
            problems.append(f"missing verdict entry for {key!r}")
            continue
        choice = str(entry.get("choice") or "").strip()
        last_choice = choice
        if entry.get("abstained") or not choice or choice.lower() == "abstain":
            problems.append(f"{key}: abstained or empty choice cannot pass")
        conf = entry.get("confidence")
        if (
            entry.get("low_confidence")
            or not isinstance(conf, (int, float))
            or isinstance(conf, bool)
            or not math.isfinite(conf)
            or not (min_confidence <= conf <= 1.0)
        ):
            problems.append(f"{key}: confidence must be finite and within [{min_confidence}, 1.0]")
        raw_quotes = entry.get("evidence_quotes") if "evidence_quotes" in entry else entry.get("evidence")
        q_probs, _ = verify_evidence_quotes(
            root, raw_quotes, goal=goal, path_keys=_PATH_KEYS, require_non_empty=True
        )
        problems.extend(f"{key}: {p}" for p in q_probs)
        ranking = _extract_sequence(entry, "ranking", problems, f"{key}: ranking must be a list")
        for ranked in ranking or ():
            if not isinstance(ranked, Mapping):
                problems.append(f"{key}: ranked entry must be a mapping")
                continue
            r_quotes = ranked.get("evidence_quotes") if "evidence_quotes" in ranked else ranked.get("evidence")
            r_probs, _ = verify_evidence_quotes(
                root, r_quotes, goal=goal, path_keys=_PATH_KEYS, require_non_empty=True
            )
            problems.extend(f"{key} ranking {ranked.get('choice')!r}: {p}" for p in r_probs)
    if problems:
        return _invalid_result(problems)
    return {"valid": True, "status": "VALID", "verdict": last_choice or "VALID", "problems": []}


def _materialize_quotes(raw: Any, *, default: Any = None) -> Any:
    if raw is None:
        return default
    if isinstance(raw, Iterable) and not isinstance(raw, (str, bytes, bytearray, Mapping)):
        return list(raw)
    return raw


def _verify_critic_verdict(
    root: Path, payload: Mapping[str, Any], *, author_agent: str, goal: str
) -> dict[str, Any]:
    problems: list[str] = []
    _check_author(payload, author_agent, problems)
    verdict = payload.get("verdict")
    findings = payload.get("findings")
    if verdict not in ("PASS", "FAIL", "BLOCKED"):
        problems.append(f"invalid critic verdict {verdict!r}")
    if not isinstance(findings, list):
        return _invalid_result(problems + ["critic findings must be a list"])
    default_page = str(payload.get("target_page") or "").strip()
    top_quotes = payload.get("evidence_quotes") if "evidence_quotes" in payload else payload.get("evidence")
    verified_count = 0
    if top_quotes is not None:
        top_items = _materialize_quotes(top_quotes)
        top_probs, _ = verify_evidence_quotes(
            root, top_items, goal=goal, default_doc_path=default_page, path_keys=_PATH_KEYS, require_non_empty=False
        )
        problems.extend(top_probs)
        if not top_probs and isinstance(top_items, list):
            verified_count += len(top_items)
    has_blocking = False
    for idx, finding in enumerate(findings):
        if not isinstance(finding, Mapping):
            problems.append(f"finding[{idx}] must be a mapping")
            continue
        if finding.get("severity") in ("blocker", "major"):
            has_blocking = True
        f_page = str(finding.get("target_page") or default_page).strip()
        f_quotes = finding.get("evidence_quotes") if "evidence_quotes" in finding else finding.get("evidence")
        if f_quotes is None and "quote" in finding:
            f_quotes = [finding]
        f_items = _materialize_quotes(f_quotes, default=[])
        f_probs, _ = verify_evidence_quotes(
            root, f_items, goal=goal, default_doc_path=f_page, path_keys=_PATH_KEYS, require_non_empty=True
        )
        problems.extend(f"finding[{idx}]: {p}" for p in f_probs)
        if not f_probs and isinstance(f_items, list):
            verified_count += len(f_items)
    if verdict == "PASS":
        if has_blocking:
            problems.append("VERDICT_CONFLICT: PASS verdict contains blocker/major findings")
        if verified_count == 0:
            problems.append("rubber-stamp PASS verdict has no evidence quotes")
    if verdict == "FAIL" and not findings:
        problems.append("FAIL verdict must include at least one finding")
    if problems:
        return _invalid_result(problems)
    return {"valid": True, "status": "VALID", "verdict": str(verdict), "problems": []}


def verify_review(
    workspace_root: Path | str,
    payload: Mapping[str, Any],
    *,
    packet: Mapping[str, Any] | None = None,
    dp_id: str | None = None,
    min_confidence: float | None = None,
    author_agent: str = "",
    goal: str = "",
) -> dict[str, Any]:
    """Verify a Stage 4 review packet, Rail B JEV verdict, or critic verdict/findings; invalid is never PASS."""
    if not isinstance(payload, Mapping):
        return _invalid_result(["review verdict payload must be a mapping"])
    root = Path(workspace_root).resolve()
    if packet is not None:
        return _verify_packet_review(root, payload, packet, author_agent=author_agent, goal=goal)
    if "verdicts" in payload:
        if min_confidence is None:
            from architect_framework.application import ports as app_ports
            from architect_framework.application.dp_registry import load_dp_contract

            min_confidence = float(load_dp_contract(app_ports.get_contract_repo(), dp_id or "DP-07")["min_confidence"])
        return _verify_rail_b_verdicts(
            root, payload, dp_id=dp_id, min_confidence=min_confidence, author_agent=author_agent, goal=goal
        )
    if payload.get("schema_version") == "ReviewCriticResult/v1" or "verdict" in payload:
        return _verify_critic_verdict(root, payload, author_agent=author_agent, goal=goal)
    return _invalid_result(["unrecognized review verdict shape"])


__all__ = ["verify_evidence", "verify_review"]
