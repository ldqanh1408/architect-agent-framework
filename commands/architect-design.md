---
description: Run the architecture design pipeline from planning to a verified completion report.
argument-hint: "[goal] [--profile seed|minimal|standard|maximal|portfolio]"
---

# `/architect-design` — design architecture

## What this does

Loads the leader protocol in `exported_skills/architect-runtime/SKILL.md` and runs the pipeline through planning, authoring, verification, and finalization.
Produces verified architecture pages and `architecture/RUN-REPORT.md`.

## Steps

1. Load `exported_skills/architect-runtime/SKILL.md` and follow its leader protocol.
2. Start or resume the run for **$ARGUMENTS** with `architect_run_start` (profiles: `seed`, `minimal`, `standard`, `maximal`, or `portfolio`). When no `--profile` is given, present the runtime's depth `SELECTION` request.
3. Advance with `architect_run_step` (CLI: `architect-runtime --workspace <dir> step`):
   - At plan `APPROVAL`, show the planned page tree (page count, bands, wave batches, and active variants) in plain words and wait for an explicit structured choice—never start authoring before approval (the user may stop here and resume later with `/architect-approve`).
   - At worker `DISPATCH`, run jobs per `details.host_call` and the active harness descriptor with host-managed parallelism unless `AAF_MAX_PARALLEL` is configured; workers commit pages only through `architect_job_complete`.
4. Finalize with `architect_run_finalize` (CLI: `architect-runtime --workspace <dir> finalize`). Treat the run as done only when the receipt is `VERIFIED`.
5. End with a link to `architecture/RUN-REPORT.md` and the "Result" line from `user_view`.

## Show the user

Relay `user_view` (`headline`, `progress`, `needs_you`, `next`).
Show requests as structured choices with option labels unchanged.
Never paste raw JSON, and never send the person to a file the runtime keeps for itself.

## If it fails

Relay the BLOCKED `user_view` and trailing `(code: ERR-...)`.
For damaged state, say "say *repair*; your pages are not touched".
