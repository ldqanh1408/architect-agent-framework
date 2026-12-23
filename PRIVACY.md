# Privacy Policy

Architect Agent Framework (`1.0.0`) runs locally on your machine. Whether any data leaves your machine depends on your **decision rail** configuration.

## 1. No telemetry, analytics, or accounts

- **No telemetry:** The CLI, MCP server, hooks, DSH Cordis adapter, and installer contain no analytics, usage counters, crash reporting, or remote telemetry endpoints.
- **No accounts:** AAF requires no sign-in or account.
- **No local web server:** `1.0.0` opens no HTTP listener and runs exclusively via CLI, stdio MCP, and host hooks.

## 2. What leaves your machine

AAF has two decision rails:

- **Rail B (or Rail A with no key configured) — zero outbound network requests from AAF:**
  When `decision-rail` is `b`, or when no decision API key is set, AAF makes **zero outbound network connections** itself. Decisions are handled locally by deterministic rules, your host's reviewer subagent, or structured questions to you.
- **Rail A (`decision-rail` set to `a`, or `auto` with a configured key) — decision requests only:**
  AAF sends **only** closed-choice decision requests, and **only** to your configured decision endpoint:
  - Default `jev` model: `https://api.typesafe.ai/v1/systemone` (or loopback `http://127.0.0.1`, `localhost`, or `[::1]` for a local System One server)
  - Custom `openai-compatible` model: the HTTPS host of your configured `base_url` (plain `http://` is accepted only on loopback hosts: `localhost`, `127.0.0.1`, or `[::1]`)
  Each request contains only the decision question, candidate option ids and labels, and bounded evidence quotes (capped at `MAX_DECISION_PAYLOAD_CHARS = 120,000` characters per request). Payloads are secret-scanned and redacted before sending, and never include full repository files, paths outside the workspace, or your API key.

**Note about your host harness:** Worker and reviewer agent turns are executed by the AI coding harness you run (such as DeepSeek Harness, Claude Code, Codex, Cursor, or Antigravity), so prompt and response traffic for those turns goes wherever your host harness sends it under that host's own privacy terms.

## 3. How to disable Rail A egress and remove keys

To guarantee zero outbound network traffic from AAF:

```bash
# Disable Rail A globally (or add --here for the current workspace only):
architect-runtime config set decision-rail b

# Remove stored API key (if set):
architect-runtime config remove-key decision
```

You can inspect the active rail, decision model, and key source (never the key value) at any time with:

```bash
architect-runtime doctor
```

## 4. What AAF writes locally and how to delete it

See [docs/operator/DATA.md](docs/operator/DATA.md) for the full write footprint:

- `<workspace>/.aaf/`: run state, journals, receipts, derived catalog, and optional workspace `secrets.json` (`.aaf/.gitignore` is `*`).
- `<workspace>/architecture/`: generated Markdown architecture pages and `architecture/RUN-REPORT.md`.
- `~/.aaf/`: user `config.json` and optional `secrets.json` (written atomically with owner-only permissions).
- Per-user receipt key store: Ed25519 signing keys per workspace under your OS local app-data/state directory (never inside the workspace).
- Optional harness registration: `architect-runtime install --harness dsh` updates `<DSH home>/cordis.patch.yml` (previewable with `--dry-run` and reversible with `architect-runtime install --harness dsh --uninstall`).

Secret-like files (`.env`, `.env.*` except `*.example`, `*.pem`, `*.key`, `id_*`, `*credentials*`, and `secrets.json`) are excluded by filename and never opened outside `architect_framework/infrastructure/llm/key_store.py`.

Removing `<workspace>/.aaf/` and `<workspace>/architecture/` deletes all workspace data; removing `~/.aaf/` and the per-user key store removes all user configuration and keys.

Questions or privacy concerns: open a discussion or issue at [GitHub Issues](https://github.com/ldqanh1408/architect-agent-framework/issues) (or a private advisory per [SECURITY.md](SECURITY.md) if sensitive).
