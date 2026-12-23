---
description: Clarify raw ideas or incomplete briefs through structured questions until Stage 0 passes.
argument-hint: "[brief or file path]"
---

# `/architect-clarify` — clarify requirements

## What this does

Starts a run if none is open and resolves Stage 0 clarification and selection requests into structured requirements.
Shows recorded assumptions before design begins.

## Steps

1. If no run is open for **$ARGUMENTS**, call `architect_run_start` with the brief or source files (CLI: `architect-runtime --workspace <dir> start --goal "<goal>" --sources <path>`).
2. Advance Stage 0 with `architect_run_step`, dispatching `requirement-clarifier-agent` when requested to scan ambiguity across:
   - actors, tenancy, and trust boundaries;
   - core workflows and state lifecycles;
   - data ownership and retention;
   - scale, throughput, and latency SLOs;
   - external integrations, compliance, and cost constraints.
3. Present each `CLARIFICATION` and `SELECTION` request in chat with recommended defaults where helpful. Submit answers via `architect_ask_user` (CLI: `architect-runtime --workspace <dir> ask-user --request-id <id> --text "<answer>"` for text, or `--option <option-id>` for selections).
4. Never fabricate SLAs, requirements, or user confirmations. Free text is never accepted for a `SELECTION` or `APPROVAL` (`ERR-INTERACTION-TEXT-NOT-ALLOWED`).
5. Repeat until the Stage 0 gate passes, then show the recorded assumptions and requirement summary (`requirements/clarified-requirements.md`).
6. End with: say *design* to continue (or run `/architect-design`).

## Show the user

Relay `user_view` (`headline`, `progress`, `needs_you`, `next`).
Show requests as structured choices with option labels unchanged.
Never paste raw JSON, and never send the person to a file the runtime keeps for itself.

## If it fails

Relay the BLOCKED `user_view` and trailing `(code: ERR-...)`.
For damaged state, say "say *repair*; your pages are not touched".
