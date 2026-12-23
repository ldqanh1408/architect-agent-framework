# Support Matrix

Runtime compatibility and honest host conformance status derived from `contracts/harnesses/*.yml`, `pyproject.toml`, `.github/workflows/ci.yml`, and `VERSION` (`1.0.0`).

- **Host status rule:** Only hosts with stored real-host T3 evidence (`host_verified: true`) are labeled `supported`. All 12 shipped descriptors carry `supported_unverified` (call shapes checked by contract tests; no stored live T3 run bundled yet, `host_verified: false`).
- **Write-guard boundary:** See [HOST_LIMITS.md](HOST_LIMITS.md) for what each descriptor declares, what hooks guard, and what requires server-side commit enforcement.
- **Out-of-scope features:** See [UNSUPPORTED.md](UNSUPPORTED.md).

## Host Support (12 Descriptors)

| Host | ID | Status | Host Verified | Enforcement | Dispatch Strategy |
|---|---|---|---|---|---|
| Google Antigravity | `antigravity` | `supported_unverified` | `false` | `server` | `native_parallel` (`invoke_subagent`, host-managed) |
| Claude Code | `claude` | `supported_unverified` | `false` | `partial` | `native_parallel` (`Task`, host-managed) |
| OpenAI Codex CLI | `codex` | `supported_unverified` | `false` | `partial` | `native_parallel` (`spawn_agent`, host-managed) |
| Cursor Agent Host | `cursor` | `supported_unverified` | `false` | `server` | `native_parallel` (`Task`, host-managed) |
| DeepSeek Harness (`dsh`) | `dsh` | `supported_unverified` | `false` | `server` | `script_parallel` (`workflow`, host-managed) |
| Generic Host Harness | `generic` | `supported_unverified` | `false` | `server` | `direct` (`workflow`, max 1) |
| Nous Research Hermes | `hermes` | `supported_unverified` | `false` | `server` | `native_parallel` (`delegate_task`, host-managed) |
| Kilo Code Agent CLI | `kilocode` | `supported_unverified` | `false` | `server` | `native_parallel` (`new_task`, host-managed) |
| Oh My Pi (`omp.sh`) CLI | `omp` | `supported_unverified` | `false` | `server` | `native_parallel` (`task`, host-managed) |
| OpenClaw Agent Host | `openclaw` | `supported_unverified` | `false` | `server` | `native_parallel` (`sessions_spawn`, host-managed) |
| OpenCode Host | `opencode` | `supported_unverified` | `false` | `server` | `direct` (`mcp__architect_runtime__architect_job_complete`, max 1) |
| Pi Coding Agent CLI | `pi` | `supported_unverified` | `false` | `server` | `native_parallel` (`subagent`, host-managed) |

## Python and OS Matrix

Declared `requires-python`: `>=3.12` (`pyproject.toml`).

| OS | Python | CI Matrix | Status |
|---|---|---|---|
| `ubuntu-latest` | `3.12` | `.github/workflows/ci.yml` | Exercised in CI |
| `ubuntu-latest` | `3.13` | `.github/workflows/ci.yml` | Exercised in CI |
| `windows-latest` | `3.12` | `.github/workflows/ci.yml` | Exercised in CI |
| `macOS` | `>=3.12` | Not in CI matrix | `unverified` |

## Host Integration Mechanisms

- **Claude Code (`claude`):** Integrates via `.claude-plugin/plugin.json`, `.mcp.json`, and `hooks/hooks.json` (`PreToolUse`, `SessionStart`, `UserPromptSubmit`, `SubagentStart`, `SubagentStop`, `PreCompact`, `Stop`). `@` file mentions do not fire tool hooks and remain unsupported (`HOST_LIMITS.md`).
- **DeepSeek Harness (`dsh`):** Integrates via the Cordis plugin under `integrations/dsh/` (`ctx.on('tools/pre-execute')` + `ctx.tools.guard`) registered by `architect-runtime install --harness dsh`.
- **Other 10 Hosts (`supported_unverified`):** Rely on server-side `architect_job_complete` validation (`PathGuard`, lease verification, write scopes, secret scanner); call shapes are covered by offline contract and E2E simulation tests without stored live T3 host runs.
