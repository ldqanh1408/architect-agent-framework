# Host limits

What each host can do, what the product can enforce, and what nobody has checked on a real host yet.

## Labels

A label never claims more than the stored proof.

- `supported`: a real run on the host is stored (`host_verified: true`) and `evidence_ref` points to that verified run record. No host has this today.
- `supported_unverified`: the call shape passed a contract test. No real run is stored (`host_verified: false`, `evidence_ref: null`).
- `experimental`: nothing beyond the descriptor is claimed.

| Host | ID | Label | Dispatch | Max parallel | Enforcement tier | Host verified | Evidence |
|---|---|---|---|---|---|---|---|
| Google Antigravity | `antigravity` | supported_unverified | native_parallel | host-managed (`null`) | server | false | none |
| Claude Code | `claude` | supported_unverified | native_parallel | host-managed (`null`) | partial | false | none |
| OpenAI Codex CLI | `codex` | supported_unverified | native_parallel | host-managed (`null`) | partial | false | none |
| Cursor Agent Host | `cursor` | supported_unverified | native_parallel | host-managed (`null`) | server | false | none |
| DeepSeek Harness (dsh) | `dsh` | supported_unverified | script_parallel | host-managed (`null`) | server | false | none |
| Generic Host Harness | `generic` | supported_unverified | direct | 1 | server | false | none |
| Nous Research Hermes Agent CLI | `hermes` | supported_unverified | native_parallel | host-managed (`null`) | server | false | none |
| Kilo Code Agent CLI | `kilocode` | supported_unverified | native_parallel | host-managed (`null`) | server | false | none |
| Oh My Pi (omp.sh) CLI | `omp` | supported_unverified | native_parallel | host-managed (`null`) | server | false | none |
| OpenClaw Agent Host | `openclaw` | supported_unverified | native_parallel | host-managed (`null`) | server | false | none |
| OpenCode Host | `opencode` | supported_unverified | direct | 1 | server | false | none |
| Pi Coding Agent CLI | `pi` | supported_unverified | native_parallel | host-managed (`null`) | server | false | none |

The descriptor in `contracts/harnesses/` is the source. `tests/test_harness_experimental.py` verifies all descriptors against it.

## What each descriptor declares and what is proven

The table below reflects the descriptor fields read by `architect_framework/infrastructure/harnesses/capability_sheet.py` (`capability_sheet()`). "Declared" is what the descriptor says. Nothing in the column "Live status" is proven on a real host.

<!-- capability-sheet:start -->
| ID | Dispatch declared | Hooks declared | Enforcement | Detected by | Live status |
|---|---|---|---|---|---|
| `antigravity` | native_parallel (invoke_subagent), host-managed | none | server | env AGY_SESSION_ID, env ANTIGRAVITY_CLI | NOT_RUN: no stored T3 run |
| `claude` | native_parallel (Task), host-managed | PreCompact, PreToolUse, SessionStart, Stop, SubagentStart, SubagentStop, UserPromptSubmit | partial | env CLAUDE_PLUGIN_ROOT, env CLAUDE_PROJECT_DIR, env CLAUDE_PLUGIN_DATA, dir .claude, dir .claude-plugin | NOT_RUN: no stored T3 run |
| `codex` | native_parallel (spawn_agent), host-managed | PreToolUse | partial | env CODEX_PLUGIN_ROOT, dir .codex, dir .codex-plugin | NOT_RUN: no stored T3 run |
| `cursor` | native_parallel (Task), host-managed | none | server | env CURSOR_PLUGIN_ROOT, dir .cursor | NOT_RUN: no stored T3 run |
| `dsh` | script_parallel (workflow), host-managed | none | server | env DSH_SESSION_ID, dir .dsh | NOT_RUN: no stored T3 run |
| `generic` | direct (workflow), up to 1 | none | server | dir .agents, fallback when nothing else matches | NOT_RUN: no stored T3 run |
| `hermes` | native_parallel (delegate_task), host-managed | none | server | env HERMES_PLUGIN_ROOT, env HERMES_SESSION_ID, dir .hermes | NOT_RUN: no stored T3 run |
| `kilocode` | native_parallel (new_task), host-managed | none | server | env KILOCODE_PLUGIN_ROOT, env KILOCODE_PROJECT_DIR, env KILOCODE_MODE, dir .kilocode | NOT_RUN: no stored T3 run |
| `omp` | native_parallel (task), host-managed | none | server | env OMP_PLUGIN_ROOT, env OMP_AGENT_DIR, env OMP_SESSION_ID, dir .omp | NOT_RUN: no stored T3 run |
| `openclaw` | native_parallel (sessions_spawn), host-managed | none | server | env OPENCLAW_PLUGIN_ROOT, env OPENCLAW_WORKSPACE, env OPENCLAW_SESSION_KEY, dir .openclaw | NOT_RUN: no stored T3 run |
| `opencode` | direct (mcp__architect_runtime__architect_job_complete), up to 1 | none | server | env OPENCODE_PLUGIN_ROOT, dir .opencode | NOT_RUN: no stored T3 run |
| `pi` | native_parallel (subagent), host-managed | none | server | env PI_PLUGIN_ROOT, env PI_CODING_AGENT_DIR, env PI_SESSION_ID, dir .pi | NOT_RUN: no stored T3 run |
<!-- capability-sheet:end -->

What the product does today for every `supported_unverified` host outside Claude Code and DSH (Google Antigravity, Codex, Cursor, Oh My Pi, Hermes, Kilo Code, OpenClaw, OpenCode, Pi, and the generic host):

- It is detected from its session signal, or chosen with `--harness`. It has a probe row (`architect_harness_probe`) and a capability row with its label.
- Dispatch call shapes are checked by contract tests. Parallel hosts declare host-managed concurrency (`max_parallel: null`), while direct hosts declare one job at a time. No stored real-host run has measured throughput.
- The write guard is the server-side check (`enforcement` is `server`). No hook of that host is registered, so no hook enforcement is claimed. Codex registers a PreToolUse guard that is not verified on a host.
- No T3 file exists for any of them. The claim is `NOT_RUN`.

## Write guard (the PreToolUse hook)

The honest level is `blocks_out_of_scope_writes_and_authority_calls`. The field `host_verified` is false: no real host run has confirmed it.

- It covers: Write, Edit, MultiEdit, NotebookEdit, apply_patch and Bash redirects or common write commands of a worker call, against the task envelope write scope and protected runtime state.
- It ALSO denies authority calls a worker must not make: the approval and trust CLI verbs (directly, through the console script, or as a module call), restricted internal control routes, a request carrying `X-Console-Token`, and READS inside the platform's key-store directory.
- It does not cover: `@` file mentions (`file_mention.intercept` is unsupported because `@` file mentions enter the host context without a tool call), shell writes through inline interpreter code (`Bash`/`PowerShell` command inspection is advisory), a host that marks no worker call, and attribution of a call to one of several concurrent jobs.

So the hook denies common file-tool writes of a worker; shell command inspection is advisory, not a sandbox, and a worker that writes through inline interpreter code gets past it.

## Facts nobody has checked on a live host

These are the owner's runs on Claude Code and DSH. Until they are stored, the status is NOT_RUN.

- That the host passes the hook payload the product expects, and marks worker calls.
- That `/architect` takes a real project to finalized verification in the host.
- Whether the host denies a write when the hook returns deny.
- That a killed run resumes, and that an expired lease is refused.
- That the installed bundle works when the host loads it.

## Other limits

- Detection uses session signals only. An install-location variable such as `DSH_HOME` never names a host. Two hosts at once is an error, not a pick.
- Tree approval binds to the plan preview digest via the structured `approve` / `reject` / `defer` choice in chat (or `architect-runtime ask-user --request-id <id> --option approve`). See [FIRST_RUN.md](FIRST_RUN.md) and [HARNESS_ONBOARDING.md](HARNESS_ONBOARDING.md).
- Parallel workers: parallel harness descriptors leave concurrency host-managed (`max_parallel: null`, overridable via `AAF_MAX_PARALLEL`); no live host run has measured maximum throughput yet. The generic host and OpenCode declare one job at a time (`max_parallel: 1`).
- Question paging & hook context caps: Claude Code's `AskUserQuestion` allows at most 4 options per question (`interaction.max_options: 4`), so AAF splits longer choice lists into pages of 4 while preserving option IDs. Claude Code's `additionalContext` hook output is bounded to fit the 10,000-character host cap observed on `2.1.330`. The runtime does not send model generation parameters (such as temperature or `max_tokens`) to hosts.
