---
description: Detect source changes, show impacted architecture pages, rework affected scope, and finalize.
argument-hint: "[what changed]"
---

# `/architect-change` — manage specification changes

## What this does

Detects changes since the last verified run, shows impacted pages grouped by folder, reworks only the affected scope, and finalizes a new receipt.

## Steps

1. Detect changes for **$ARGUMENTS** via `architect_runs_control` (`action: "detect"`) or CLI:

   ```
   architect-runtime --workspace <dir> change detect --json
   architect-runtime --workspace <dir> change impact --json
   architect-runtime --workspace <dir> change reopen --json
   ```

2. Compute impact (`architect_runs_control` with `action: "impact"`, or `change impact`), show the affected pages grouped by folder in plain words, and present the impact `SELECTION` choice.
3. Reopen only the impacted scope (`architect_runs_control` with `action: "reopen_change"`, or `change reopen`). Note the vocabulary mapping:

| Surface | Actions |
|---|---|
| MCP `architect_runs_control` | `detect`, `impact`, `reopen_change` (unknown actions fail closed with `ERR-CONTROL-ACTION-UNKNOWN`) |
| CLI `change` sub-verbs | `detect`, `impact`, `reopen` |

4. Finalizing before recomputing impacted pages is refused (`ERR-CHANGE-RECOMPUTE-REQUIRED`).
5. Rework and verify impacted pages following `exported_skills/architect-runtime/SKILL.md` (`architect_run_step`, worker commits via `architect_job_complete`), then call `architect_run_finalize` to issue a fresh `VERIFIED` receipt (the prior receipt is retained as superseded).
6. End with a link to `architecture/RUN-REPORT.md` and a plain summary of what changed.

## Show the user

Relay `user_view` (`headline`, `progress`, `needs_you`, `next`).
Show the impact `SELECTION` request as structured choices with option labels unchanged.
Never paste raw JSON, and never send the person to a file the runtime keeps for itself.

## If it fails

Relay the BLOCKED `user_view` and trailing `(code: ERR-...)`.
For damaged state, say "say *repair*; your pages are not touched".
