---
description: Check this project folder and get it ready for a first run.
argument-hint: "[no arguments needed]"
---

# `/architect-onboard` — get this folder ready

## What this does

Checks that the Architect tools see this folder, summarizes what is inside in plain words, and offers the first run.
Changes nothing unless the user agrees to a step below.

### What leaves the machine

On Rail A, Architect sends only redacted decision requests (the question, option ids and labels, and quoted evidence) to your configured decision endpoint; on Rail B, nothing leaves the machine through Architect. Worker and reviewer text goes wherever your harness sends it.

Rail A activates when `AAF_DECISION_API_KEY` is exported (or stored via `architect-runtime config set-key decision`); otherwise Rail B runs offline by default.

## Steps

1. **Check the install.** Call `architect_doctor`.
   - If the Architect tools are unavailable, read `ONBOARDING.md` in the plugin folder and follow its install section for the active harness. Ask before any write outside this folder, state in one sentence that a restart is needed once after the first install, then stop.
   - If `architect_doctor` reports a failing check, show it with its fix and stop.
2. **Summarize the folder.** Run read-only `architect-runtime onboard` in the project folder and show the folder path from its `user_view`. Report source files by kind, skipped files with reasons, existing pages in `architecture/`, and whether old runtime state is present.
3. **Incompatible runtime state.** If the check reports incompatible state, explain the finding and recommend backing up the workspace before following the recovery guide. Stop until the user has reviewed the backup.
4. **Version control (only if `ignore_runtime_folder` is offered).** Ask whether to add `ignore_entry` to `.gitignore`. If confirmed, make that edit with the harness file edit tool.
5. **First run.** End with the first-run sentence from `user_view` `next`: say what you want documented, or run `/architect-design`.

## Show the user

Relay `user_view` (`headline`, `progress`, `needs_you`, `next`, `command`, and `workspace`).
Show requests as structured choices with counts, file names, and option labels exact.
Never paste raw JSON, and never send the person to a file the runtime keeps for itself.

## If it fails

Relay the BLOCKED `user_view` and trailing `(code: ERR-...)`.
If this folder is refused (`ERR-WORKSPACE-NOT-A-PROJECT`), tell the user to open their project folder and run `/architect-onboard` again.
For damaged state, say "say *repair*; your pages are not touched".
