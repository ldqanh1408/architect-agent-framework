# Onboarding per harness

Architect follows a two-step lifecycle: **install once per machine** for your host, then run **per-folder onboarding** (`/architect-onboard` or `architect-runtime onboard`) in any project directory after configuring the host's MCP connection. Some experimental hosts require manual configuration.

All 12 harness descriptors live under `contracts/harnesses/`. See [HOST_LIMITS.md](HOST_LIMITS.md) for current conformance labels (`0 supported`, `12 supported_unverified`, `0 experimental`) and [INSTALL.md](INSTALL.md) for isolated bundle/wheel installation.

## Numeric settings in descriptors

- `max_parallel: null` leaves concurrency host-managed on all 10 parallel descriptors. The 2 direct descriptors (`generic`, `opencode`) declare `1` because there is no subagent dispatch tool. Set `AAF_MAX_PARALLEL` to a positive integer to override the declared limit.
- Claude Code's `interaction.max_options: 4` reflects the host `AskUserQuestion` tool limit and controls how many choices the runtime places on each question page while preserving option IDs.
- Descriptors carry no runtime generation caps (`temperature`, `max_tokens`, `top_p`, `seed`, or `repetition_penalty`); the runtime never sends generation parameters to a host harness.

## How workspace resolution works

When an MCP server or hook starts without `--workspace`, it resolves the workspace directory in strict order:

1. The harness descriptor's `project_dir_env_vars` (for example `CLAUDE_PROJECT_DIR` on Claude Code).
2. MCP client `roots` when the client offers the roots capability.
3. The process working directory (`cwd`).

Starting inside the plugin's own root, the user's home directory, or a filesystem root is refused fail-closed with `ERR-WORKSPACE-NOT-A-PROJECT`.

## Supported-unverified hosts

### Claude Code (`claude`)

- **Descriptor:** `contracts/harnesses/claude.yml` (`supported_unverified`, `native_parallel` parallel `Task` calls with host-managed concurrency, `enforcement_tier: partial`, hooks declared: `PreToolUse`, `SessionStart`, `UserPromptSubmit`, `SubagentStart`, `SubagentStop`, `PreCompact`, `Stop`).
- **Detection signals:** `CLAUDE_PLUGIN_ROOT`, `CLAUDE_PROJECT_DIR`, `CLAUDE_PLUGIN_DATA`, or `.claude` / `.claude-plugin`.
- **Machine install (once):** install the runtime as described in [Install](INSTALL.md), then launch Claude Code with `claude --plugin-dir <absolute-plugin-root>` from the activated environment, or use the host's plugin installer.

- **Per-folder onboard:** open the project in Claude Code and run `/architect-onboard`, or verify from a terminal:

  ```bash
  architect-runtime --workspace <your-project> onboard --harness claude
  architect-runtime --workspace <your-project> doctor --harness claude
  ```

### DeepSeek Harness (`dsh`)

- **Descriptor:** `contracts/harnesses/dsh.yml` (`supported_unverified`, `script_parallel` synchronous `workflow` barrier with host-managed concurrency, `enforcement_tier: server`, Cordis plugin under `integrations/dsh/`, `interaction.mode: chat_turn`).
- **Detection signals:** `DSH_SESSION_ID` or `.dsh`.
- **Machine install (once):** DSH has no built-in plugin marketplace, so register the managed MCP client and Cordis plugin block in your DSH home patch (`$DSH_HOME/cordis.patch.yml` or `~/.dsh/cordis.patch.yml`):

  ```bash
  architect-runtime install --harness dsh --dry-run
  architect-runtime install --harness dsh
  ```

  To remove the managed block cleanly (restoring the `.aaf-backup` if unchanged):

  ```bash
  architect-runtime install --harness dsh --uninstall
  ```

  Restart DSH once after the first machine install. If `install` reports `CONFLICT`, a manual entry already exists in `cordis.patch.yml`; inspect and remove the manual entry rather than overwriting.

- **Per-folder onboard:** open any project folder in DSH and run `/architect-onboard`, or verify from a terminal:

  ```bash
  architect-runtime --workspace <your-project> onboard --harness dsh
  architect-runtime --workspace <your-project> doctor --harness dsh
  ```

## Additional supported-unverified hosts

All ten remaining descriptors also carry `conformance: supported_unverified`, `host_verified: false`, and no stored T3 run (see [UNSUPPORTED.md](UNSUPPORTED.md) and [HOST_LIMITS.md](HOST_LIMITS.md)):

| Host | ID | `mcp_install` | Detection signals | Per-folder check / onboard command |
|---|---|---|---|---|
| OpenAI Codex CLI | `codex` | `manifest` (`.codex-plugin/plugin.json`, `codex.mcp.json`) | `CODEX_PLUGIN_ROOT`, `.codex`, `.codex-plugin` | `architect-runtime --workspace <dir> onboard --harness codex` |
| Google Antigravity | `antigravity` | `manual` | `AGY_SESSION_ID`, `ANTIGRAVITY_CLI` | `architect-runtime --workspace <dir> onboard --harness antigravity` |
| Cursor Agent Host | `cursor` | `manual` | `CURSOR_PLUGIN_ROOT`, `.cursor` | `architect-runtime --workspace <dir> onboard --harness cursor` |
| Nous Research Hermes | `hermes` | `home_patch` (manual setup today) | `HERMES_PLUGIN_ROOT`, `HERMES_SESSION_ID`, `.hermes` | `architect-runtime --workspace <dir> onboard --harness hermes` |
| Kilo Code Agent CLI | `kilocode` | `home_patch` (manual setup today) | `KILOCODE_PLUGIN_ROOT`, `KILOCODE_PROJECT_DIR`, `KILOCODE_MODE`, `.kilocode` | `architect-runtime --workspace <dir> onboard --harness kilocode` |
| Oh My Pi CLI | `omp` | `home_patch` (manual setup today) | `OMP_PLUGIN_ROOT`, `OMP_AGENT_DIR`, `OMP_SESSION_ID`, `.omp` | `architect-runtime --workspace <dir> onboard --harness omp` |
| OpenClaw Agent Host | `openclaw` | `home_patch` (manual setup today) | `OPENCLAW_PLUGIN_ROOT`, `OPENCLAW_WORKSPACE`, `OPENCLAW_SESSION_KEY`, `.openclaw` | `architect-runtime --workspace <dir> onboard --harness openclaw` |
| OpenCode Host | `opencode` | `manual` | `OPENCODE_PLUGIN_ROOT`, `.opencode` | `architect-runtime --workspace <dir> onboard --harness opencode` |
| Pi Coding Agent CLI | `pi` | `home_patch` (manual setup today) | `PI_PLUGIN_ROOT`, `PI_CODING_AGENT_DIR`, `PI_SESSION_ID`, `.pi` | `architect-runtime --workspace <dir> onboard --harness pi` |
| Generic Host Harness | `generic` | `manual` | `.agents` (fallback when nothing else matches) | `architect-runtime --workspace <dir> onboard --harness generic` |

For `manual` hosts — and for `home_patch` hosts other than DSH (automated `architect-runtime install` currently implements only `dsh`) — configure the host to start the MCP server directly. Use the installed interpreter's absolute path if the host cannot find the runtime. The isolated installer writes `<dest>/mcp.json` as a starting point. Pass `--harness <id>` when the host does not set a session environment variable.

```bash
architect-runtime mcp --harness <id>
```

## Google Antigravity

With `architect-runtime` on PATH, run these commands from your project directory. The first checks the selected harness. The second adds or updates the named stdio server in Antigravity CLI.

```bash
architect-runtime --workspace . doctor --harness antigravity
agy mcp add architect-runtime -- architect-runtime mcp --harness antigravity
```

To use a source checkout, replace the command after `--` with `python "/absolute/path/to/scripts/architect_runtime.py" --bootstrap mcp --harness antigravity`. Restart the host session and check that the server exposes `architect_harness_probe`. Use the explicit ID even if your launcher supplies one of AAF's optional session hints. A shared `.agents/` directory alone selects `generic`.

AAF renders [Antigravity subagent calls](https://antigravity.google/docs/hooks/) with one `Subagents` entry per job. Each [worker](https://antigravity.google/docs/subagents/) inherits the workspace and receives the full pointer prompt. Concurrency is host-managed by default (`max_parallel: null`, overridable via `AAF_MAX_PARALLEL`). This `supported_unverified` harness has server-side enforcement only and no stored T3 run.

## Workspace state during onboarding

- `architect-runtime onboard` is **read-only** by default. It never creates `.aaf/` or modifies existing `architecture/` pages.
- If onboarding reports incompatible state, preserve a backup of `.aaf/` and consult [Recovery](RECOVERY.md).
- For a terminal check, run `architect-runtime --workspace <dir> onboard --harness <id>`.
