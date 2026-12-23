# Not supported

This page lists what the product does not do. It is here so that you do not look for it.

## Hosts

- No host is `supported` yet. That label needs a stored real-host run, and none exists. See [HOST_LIMITS.md](HOST_LIMITS.md).
- All 12 shipped hosts (`antigravity`, `claude`, `codex`, `cursor`, `dsh`, `generic`, `hermes`, `kilocode`, `omp`, `openclaw`, `opencode`, `pi`) are `supported_unverified`: call shapes are checked by contract tests, with no live run and no stored T3 file yet (`host_verified: false`).
- Outside Claude Code and Codex (which declare unverified PreToolUse guards), all other hosts have no hook enforcement beyond server-side validation. See HOST_LIMITS.md.
- A host that marks no worker call gets no write guard (see HOST_LIMITS.md).

## Features

- Architect runs through a CLI, an MCP server, and host hooks — there is no web UI or HTTP listener. Read a run with `architect-runtime observe`, check it with `architect-runtime verify`, and read the Markdown pages and `RUN-REPORT.md` in the project's architecture folder directly.
- Free-text replies such as `"yes"` or hand-edited approval fields never approve a plan tree. Choose the structured `approve` option in chat (or `architect-runtime ask-user --request-id <id> --option approve`) bound to the current plan digest.
- One run owns one workspace. You can run AAF on as many separate project folders as you want (each keeps its own isolated `.aaf/` state and signing key), but there is no central registry listing all projects together or coordinating one run across multiple repositories.
- Frames are selected during `architect_run_start` (`architect-runtime start`); there is no standalone routing binary.


