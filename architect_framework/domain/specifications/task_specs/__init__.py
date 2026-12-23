"""Task Specifications V1–V6 Package (`architect_framework.domain.specifications.task_specs`)."""
from __future__ import annotations

from architect_framework.domain.specifications.task_specs.anchoring import (
    AnchorResolver,
    EvidenceAnchoringSpec,
)
from architect_framework.domain.specifications.task_specs.entailment import EntailmentAuditSpec
from architect_framework.domain.specifications.task_specs.polarity_and_instruction import (
    PolarityAndInstructionSpec,
)

__all__ = [
    "AnchorResolver",
    "EntailmentAuditSpec",
    "EvidenceAnchoringSpec",
    "PolarityAndInstructionSpec",
]
