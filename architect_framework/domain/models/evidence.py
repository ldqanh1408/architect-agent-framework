"""Evidence Reference & Unknown Claim Domain Value Objects (`WO-V15-01` / `AX-12`, `AX-15`)."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
from typing import Any

@dataclass(frozen=True)
class EvidenceRef:
    """Grounded citation pointing to an exact substring (`[start_char:end_char]`) of a source document."""

    doc_path: str
    start_char: int
    end_char: int
    quote: str
    quote_sha256: str

    def __init__(
        self,
        doc_path: str = "",
        start_char: int = 0,
        end_char: int = 0,
        quote: str = "",
        quote_sha256: str = "",
        *,
        source_path: str = "",
        line_start: int | None = None,
        line_end: int | None = None,
        verbatim_quote: str = "",
        sha256_span: str = "",
    ) -> None:
        eff_doc = doc_path or source_path or "source.md"
        eff_quote = quote or verbatim_quote or ""
        eff_sha = quote_sha256 or sha256_span or hashlib.sha256(eff_quote.encode("utf-8")).hexdigest()
        eff_start = int(start_char)
        eff_end = int(end_char) if int(end_char) > int(start_char) else (eff_start + len(eff_quote))
        object.__setattr__(self, "doc_path", str(eff_doc))
        object.__setattr__(self, "start_char", eff_start)
        object.__setattr__(self, "end_char", eff_end)
        object.__setattr__(self, "quote", str(eff_quote))
        object.__setattr__(self, "quote_sha256", str(eff_sha))

    def to_dict(self) -> dict[str, Any]:
        """Serialize `EvidenceRef` to a plain dictionary."""
        return asdict(self)

@dataclass(frozen=True)
class UnknownClaim:
    """Explicit declaration that a required field is unknown in the source documents (`AX-13`)."""

    status: str = "unknown"
    reason: str = ""
    searched_in: tuple[str, ...] = ()

    def __init__(
        self,
        status: str = "unknown",
        reason: str = "",
        searched_in: tuple[str, ...] | list[str] = (),
        *,
        field_path: str = "",
        impact: str = "",
    ) -> None:
        if field_path and not reason:
            reason = f"Unspecified at {field_path} ({impact})"
        object.__setattr__(self, "status", str(status or "unknown"))
        object.__setattr__(self, "reason", str(reason or ""))
        object.__setattr__(self, "searched_in", tuple(str(x) for x in (searched_in or ())))

    def to_dict(self) -> dict[str, Any]:
        """Serialize `UnknownClaim` to a plain dictionary."""
        return {
            "status": self.status,
            "reason": self.reason,
            "searched_in": list(self.searched_in),
        }
