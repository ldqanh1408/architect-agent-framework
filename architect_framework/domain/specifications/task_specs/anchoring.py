"""V2 Evidence Anchoring Specification & AnchorResolver (`EvidenceAnchoringSpec`, `AnchorResolver` — `WO-V16-05`, `J3`).

Resolves verbatim `evidence_quotes` (`{doc_path, quote}`) to exact character spans `(start_char, end_char, quote_sha256)`
in `doc_inputs[doc_path]` so LLMs never have to count character offsets manually (`F-16-23`, `J3`).
"""
from __future__ import annotations

import hashlib
import re
from typing import Any, Mapping
import unicodedata

from architect_framework.domain.models.evidence import EvidenceRef
from architect_framework.domain.models.task_envelope import TaskEnvelope
from architect_framework.domain.models.task_result import TaskResult
from architect_framework.domain.models.violation import Violation
from architect_framework.domain.utils.chunking import extract_span

def normalize_text_for_anchoring(text: str) -> str:
    """Normalize text to Unicode NFC for deterministic span offset verification."""
    return unicodedata.normalize("NFC", str(text or ""))

class AnchorResolutionError(ValueError):
    """Raised when a quote cannot be uniquely anchored in the source document (`J3`, `M-96`)."""

class AnchorResolver:
    """Deterministic `quote -> (start_char, end_char, quote_sha256)` resolver (`J3`)."""

    def __init__(self, source_texts: Mapping[str, str] | None = None) -> None:
        self.source_texts = {str(k): str(v) for k, v in (source_texts or {}).items()}

    @staticmethod
    def resolve(doc_path: str, quote: str, doc_text: str) -> EvidenceRef:
        """Locate `quote` inside `doc_text` and return a verified `EvidenceRef` or raise `ValueError`."""
        norm_doc = normalize_text_for_anchoring(doc_text)
        norm_quote = normalize_text_for_anchoring(quote).strip()
        if not norm_quote:
            raise ValueError(f"ERR-V2-EMPTY-QUOTE: Empty quote for doc_path={doc_path!r}")

        matches = [m.start() for m in re.finditer(re.escape(norm_quote), norm_doc)]
        if len(matches) > 1 and len(norm_quote) < 12:
            raise AnchorResolutionError(f"ERR-V2-AMBIGUOUS-QUOTE: Quote {norm_quote!r} matched {len(matches)} locations in {doc_path!r} (M-96)")
        if matches:
            idx = matches[0]
            end_idx = idx + len(norm_quote)
            exact_sub = extract_span(norm_doc, idx, end_idx)
            q_sha = hashlib.sha256(exact_sub.encode("utf-8")).hexdigest()
            return EvidenceRef(
                doc_path=doc_path,
                start_char=idx,
                end_char=end_idx,
                quote=exact_sub,
                quote_sha256=q_sha,
            )

        # Fallback: whitespace-flexible regex match over the normalized document
        tokens = [re.escape(tok) for tok in norm_quote.split() if tok]
        if tokens:
            ws_pat = re.compile(r"\s+".join(tokens))
            m = ws_pat.search(norm_doc)
            if m is not None:
                start_idx, end_idx = m.start(), m.end()
                exact_sub = extract_span(norm_doc, start_idx, end_idx)
                q_sha = hashlib.sha256(exact_sub.encode("utf-8")).hexdigest()
                return EvidenceRef(
                    doc_path=doc_path,
                    start_char=start_idx,
                    end_char=end_idx,
                    quote=exact_sub,
                    quote_sha256=q_sha,
                )

        raise ValueError(
            f"ERR-V2-SUBSTRING-MISMATCH: Quote {norm_quote!r} not found in {doc_path!r}."
        )

class EvidenceAnchoringSpec:
    """V2: Verifies every `EvidenceRef` in `result.evidence_map` and inline `evidence_quotes` via `AnchorResolver`."""

    spec_id = "V2"

    def evaluate(self, envelope: TaskEnvelope, result: TaskResult) -> tuple[Violation, ...]:
        """Verify every `EvidenceRef` in `result.evidence_map` and inline `evidence_quotes` against `envelope.inputs`."""
        violations: list[Violation] = []
        docs_by_path = {inp.path: normalize_text_for_anchoring(inp.content) for inp in envelope.inputs}

        for jpath, refs in sorted(result.evidence_map.items()):
            for idx, ref in enumerate(refs):
                r_loc = f"{jpath}#evidence[{idx}]"
                if ref.doc_path not in docs_by_path:
                    violations.append(
                        Violation(
                            spec_id="V2",
                            code="ERR-V2-UNKNOWN-DOC",
                            json_path=r_loc,
                            message=f"EvidenceRef doc_path={ref.doc_path!r} is not in TaskEnvelope.inputs.",
                            remediation_hint=f"Cite one of {sorted(docs_by_path.keys())}.",
                        )
                    )
                    continue
                doc_text = docs_by_path[ref.doc_path]
                if ref.start_char < 0 or ref.end_char <= ref.start_char or ref.end_char > len(doc_text):
                    violations.append(
                        Violation(
                            spec_id="V2",
                            code="ERR-V2-SPAN-BOUNDS",
                            json_path=r_loc,
                            message=f"Span [{ref.start_char}:{ref.end_char}] out of bounds for {ref.doc_path!r} (len={len(doc_text)}).",
                            remediation_hint="Provide exact 0-indexed character offsets or let AnchorResolver resolve the quote.",
                        )
                    )
                    continue
                actual_sub = extract_span(doc_text, ref.start_char, ref.end_char)
                norm_quote = normalize_text_for_anchoring(ref.quote)
                if actual_sub != norm_quote:
                    violations.append(
                        Violation(
                            spec_id="V2",
                            code="ERR-V2-SUBSTRING-MISMATCH",
                            json_path=r_loc,
                            message=f"Source substring at [{ref.start_char}:{ref.end_char}] does not match cited quote.",
                            remediation_hint="Copy verbatim substring from the source document.",
                        )
                    )
                expected_sha = hashlib.sha256(norm_quote.encode("utf-8")).hexdigest()
                if ref.quote_sha256 != expected_sha:
                    violations.append(
                        Violation(
                            spec_id="V2",
                            code="ERR-V2-QUOTE-HASH-MISMATCH",
                            json_path=r_loc,
                            message=f"quote_sha256={ref.quote_sha256!r} != sha256(quote)={expected_sha!r}.",
                            remediation_hint=f"Set quote_sha256 to {expected_sha!r}.",
                        )
                    )

        # Also validate any inline ClaimWithQuote.evidence_quotes in result.payload
        for jpath, eq_list in self._iter_inline_evidence_quotes(result.payload, "$"):
            for idx, eq in enumerate(eq_list):
                r_loc = f"{jpath}.evidence_quotes[{idx}]"
                d_path = str(eq.get("doc_path") or "")
                q_str = str(eq.get("quote") or "")
                if d_path not in docs_by_path:
                    violations.append(
                        Violation(
                            spec_id="V2",
                            code="ERR-V2-UNKNOWN-DOC",
                            json_path=r_loc,
                            message=f"Inline evidence_quote doc_path={d_path!r} is not in TaskEnvelope.inputs.",
                            remediation_hint=f"Cite one of {sorted(docs_by_path.keys())}.",
                        )
                    )
                    continue
                try:
                    AnchorResolver.resolve(d_path, q_str, docs_by_path[d_path])
                except ValueError as exc:
                    violations.append(
                        Violation(
                            spec_id="V2",
                            code="ERR-V2-SUBSTRING-MISMATCH",
                            json_path=r_loc,
                            message=str(exc),
                            remediation_hint="Provide a verbatim quote from the source document.",
                        )
                    )

        return tuple(violations)

    def _iter_inline_evidence_quotes(self, node: Any, path: str) -> list[tuple[str, list[dict[str, Any]]]]:
        out: list[tuple[str, list[dict[str, Any]]]] = []
        if isinstance(node, dict):
            if isinstance(node.get("evidence_quotes"), list):
                out.append((path, [x for x in node["evidence_quotes"] if isinstance(x, dict)]))
            for k, v in node.items():
                if k != "evidence_quotes":
                    out.extend(self._iter_inline_evidence_quotes(v, f"{path}.{k}"))
        elif isinstance(node, list):
            for idx, item in enumerate(node):
                out.extend(self._iter_inline_evidence_quotes(item, f"{path}[{idx}]"))
        return out
