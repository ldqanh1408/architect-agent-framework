---
description: Show workspace status, list available skills, or route a request to one command without starting a run.
argument-hint: "[status | skills | route <request>]"
---

# `/architect` — status, skills, and routing

## What this does

Inspects workspace health, lists available skills and user roots, or recommends one command for a request.
Read-only: never starts a run or modifies files.

## Steps

Inspect **$ARGUMENTS** (default: `status` in `.`):
1. `status`: call `architect_doctor` and `architect_runs_observe` (plus `architect_capabilities` or `architect_harness_probe` if harness diagnostics are needed).
   - Report run progress, verification state, and completion receipt status separately; never invent a completion figure.
   - Include a link to `architecture/RUN-REPORT.md` when present.
2. `skills`: call `architect_skill` with `action: "list"`; to inspect a particular skill, pass `action: "inspect"` and its `skill_id`. Report available domains and tasks, user skill roots, rejected leaves with their reason, and how to add a root (`architect-runtime config add skill-root <dir>`).
3. `route <request>`: read real metadata with `architect_skill` and suggest one command (`/architect-onboard`, `/architect-clarify`, `/architect-design`, `/architect-approve`, `/architect-verify`, or `/architect-change`).
4. Shell equivalents (`architect-cli` and `architect-runtime` share one parser; pass global `--workspace <dir>` before the verb):

| Command | Purpose |
|---|---|
| `architect-runtime observe` | Read-only run status and artifacts. |
| `architect-runtime doctor` | Read-only contract, skill, and environment diagnostics. |
| `architect-runtime onboard` | Read-only project folder check. |
| `architect-runtime skills list [--overrides]` | List skill roots, overrides, and rejected leaves. |
| `architect-runtime config [--setting <name>]` | Show effective settings and winning layer. |
| `architect-runtime repair` | Quarantine damaged runtime state and rebuild derived data. |
| `architect-runtime control {stop,resume,repair,reopen}` | Run control (MCP `architect_runs_control` refuses unknown actions with `ERR-CONTROL-ACTION-UNKNOWN`). |
| `architect-runtime install --harness dsh [--dry-run]` | Register the MCP server for DSH after user confirmation. |
| `architect-runtime mcp` | Run the MCP stdio server. |
| `architect-runtime hook [event]` | Harness lifecycle hook entrypoint. |

5. Recommend one next command based on the observed workspace state:

| Observed state | Recommend |
|---|---|
| Folder not yet onboarded | `/architect-onboard` |
| Brief needs clarification | `/architect-clarify` |
| Ready to plan or resume run | `/architect-design` |
| Open plan approval waiting | `/architect-approve` |
| Run finished; check receipt | `/architect-verify` |
| Sources changed after receipt | `/architect-change` |
| Damaged saved runtime state | `architect-runtime repair`, then `/architect-verify` |

6. End with that single recommended next command without modifying files.

## Show the user

Relay `user_view` (`headline`, `progress`, `needs_you`, `next`, and `command`).
Show pending requests as structured choices with option labels unchanged.
Never paste raw JSON, and never send the person to a file the runtime keeps for itself.

## If it fails

Relay the BLOCKED `user_view` and trailing `(code: ERR-...)`.
For damaged state, say "say *repair*; your pages are not touched".
