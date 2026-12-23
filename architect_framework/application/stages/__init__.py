"""Typed Stage 0..4 Services Package (PROBE-001/002, HARV-001/002, TREE-001/002, AUTH-001/002, VER-001/002, CTX-001/002).

Invariants:
1. Export all Stage 0-4 services conforming to the pipeline state machine.
2. Standardized typed interfaces for subagent dispatch, verification, and receipt generation.
"""

from .stage0_probe import AmbiguityQuestion, ProjectPassport, SourceInventoryScanner, SourceRecord, Stage0ProbeService
from .stage1_harvest import HarvestDemand, SourceUnit, Stage1HarvestService, SuPartitioner
from .stage2_tree import PlannedNode, Stage2TreePlanner, Stage2TreePlannerService, TreePreview
from .stage3_wave import Stage3WaveAuthoring, Stage3WaveAuthoringService, WaveJob
from .stage4_verify import CompletionReceipt, DagVerificationReport, Stage4VerificationService

__all__ = [
    "AmbiguityQuestion",
    "CompletionReceipt",
    "DagVerificationReport",
    "HarvestDemand",
    "PlannedNode",
    "ProjectPassport",
    "SourceInventoryScanner",
    "SourceRecord",
    "SourceUnit",
    "Stage0ProbeService",
    "Stage1HarvestService",
    "Stage2TreePlanner",
    "Stage2TreePlannerService",
    "Stage3WaveAuthoring",
    "Stage3WaveAuthoringService",
    "Stage4VerificationService",
    "SuPartitioner",
    "TreePreview",
    "WaveJob",
]
