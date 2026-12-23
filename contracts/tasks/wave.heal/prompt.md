# Task Contract Prompt: `wave.heal` (`v1.0.0`)

## Purpose
Apply targeted healing to specific pages with verified findings emitted by Critic or JEV without full page rewriting or regressing existing verified sections.

## Mandatory Verification Rules
- Address exact findings reported in findings list.
- Do not modify unflagged H2 sections.
- Preserve all existing normative IDs and fitness rows.
- Emit `WaveHealResult/v1` summarizing resolved defect items.
