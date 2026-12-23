# Task Contract Prompt: `review.consistency` (`v1.0.0`)

## Purpose
Execute independent cross-domain boundary and seam consistency audits across Bounded Contexts and shared entity models in conjunction with JEV `DP-COHERE`.

## Mandatory Verification Rules
- Verify field-for-field and type-for-type alignment across cross-domain API routes and Event contracts.
- Flag mismatched HTTP codes, partition keys, or conflicting entity definitions.
- Classify severity (`blocker`, `major`, `minor`) and provide required harmonization steps.
