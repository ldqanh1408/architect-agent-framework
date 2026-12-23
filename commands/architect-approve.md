---
description: Resume an open plan approval in chat and record the user's structured choice.
argument-hint: "[no arguments needed]"
---

# `/architect-approve` — approve the plan

## What this does

Resumes an open plan approval in a new chat by fetching the pending request, showing the plan summary, and offering the structured choice.
Nothing else is needed: no digest and no terminal step.

## Steps

1. Call `architect_runs_observe` (or `architect_run_step`) to fetch the open `APPROVAL` request (`approve_tree`) and its plan summary.
2. Show the plan summary (planned page count, bands/folders, waves, and active variants) and offer the structured choices in chat. Do not answer for the user.

| Option (`option_id`) | Effect |
|---|---|
| `approve` | Records approval bound to the current plan digest and allows authoring to proceed. |
| `reject` | Returns to planning so the plan can be revised with the user's reason. |
| `defer` | Leaves the request open so the user can decide later. |

3. Pass the chosen option to `architect_ask_user` with `request_id` and `option_id` (include reason text only when `option_id` is `reject`).
4. Respect binding rules:
   - Free text alone is never accepted as approval (`ERR-INTERACTION-TEXT-NOT-ALLOWED`).
   - If the plan changes before approval, the old request is invalidated (`ERR-INTERACTION-STALE`); step again to fetch the fresh request.
   - Plan approval is separate from finalization; only `architect_run_finalize` signs a completion receipt.
5. End with the next step returned in `user_view` (typically `/architect-design` to continue).

## Show the user

Relay `user_view` (`headline`, `progress`, `needs_you`, `next`).
Show the approval request as structured choices with option labels unchanged.
Never paste raw JSON, and never send the person to a file the runtime keeps for itself.

## If it fails

Relay the BLOCKED `user_view` and trailing `(code: ERR-...)`.
For damaged state, say "say *repair*; your pages are not touched".
