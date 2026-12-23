# Data retention, deletion, and offline snapshots

Where Architect Agent Framework writes files, how to delete them cleanly, and how to export and verify a portable offline snapshot. (For detailed `.aaf/` internal state and lease/cache retention rules, see [Data, Storage Layout, and Retention](DATA_RETENTION.md).)

## 1. Complete write footprint

AAF runs locally. Outside an explicit snapshot destination you pass to `--out`, AAF writes only to these locations (workspace, `~/.aaf/`, receipt key store, and optional harness install config):

| Location | What lives there | Notes |
|---|---|---|
| `<workspace>/.aaf/` | Runtime state, journals, receipts, derived catalog, and optional workspace `secrets.json` | `.aaf/.gitignore` is `*`; never hand-edited. |
| `<workspace>/architecture/` | Generated Markdown pages and `architecture/RUN-REPORT.md` | Your own source files outside `architecture/` are never modified. |
| `~/.aaf/` | User settings (`config.json`) and optional user `secrets.json` | `secrets.json` is written with owner-only permissions (`0600` on POSIX, owner-only ACL on Windows). |
| Per-user receipt key store | Ed25519 private signing key per workspace | Absolute per-user directory, never under the process working directory: `%LOCALAPPDATA%/architect-agent-framework/keys/<workspace_id>` (Windows), `~/Library/Application Support/architect-agent-framework/keys/<workspace_id>` (macOS), `$XDG_STATE_HOME/architect-agent-framework/keys/<workspace_id>` (Linux), or the absolute path in `AAF_KEY_STORE`. |
| Harness configuration (`install` only) | Managed MCP/plugin block in `<DSH home>/cordis.patch.yml` | Written only when you run `architect-runtime install --harness dsh`. A first edit saves a `.aaf-backup` copy; Claude Code writes nothing outside its plugin directory. See [INSTALL.md](INSTALL.md). |

No data is uploaded to any retention or telemetry service. Files remain on disk under your control until you remove them.

## 2. Deleting data (no delete command)

There is **no delete command** in `architect-cli` or `architect-runtime`.

- **Delete workspace runtime state only:** remove `<workspace>/.aaf/`. This forgets run history, receipts, and workspace keys while keeping your generated pages under `<workspace>/architecture/`.
- **Delete all workspace artifacts:** remove both `<workspace>/.aaf/` and `<workspace>/architecture/`. Removing `.aaf/` and `architecture/` is the only workspace deletion needed.
- **Remove stored API keys:** delete `~/.aaf/secrets.json` (or `<workspace>/.aaf/secrets.json`), or run:

```
architect-cli config remove-key decision
```

- **Remove user config, receipt keys, and harness registration (optional):** remove `~/.aaf/`, delete the per-user receipt key store directory above if you no longer need to sign receipts for that workspace, and remove the DSH registration with:

```
architect-runtime install --harness dsh --uninstall
```

## 3. Portable offline snapshots (`snapshot export` and `snapshot verify`)

Export a static, read-only snapshot of a workspace in any run state to an empty or new folder outside `.aaf/`:

```
architect-cli --workspace <project> snapshot export --out <snapshot-folder>
architect-cli snapshot verify <snapshot-folder>
```

### What a snapshot contains

- `pages/` — static HTML source views of Markdown pages under the declared document roots (`architecture/` and `documents/`).
- `run-report.html` — static HTML view of `architecture/RUN-REPORT.md` when present (kept at the snapshot root, outside `pages/`).
- `plan.json`, `ledger-summary.json`, `receipt-status.json` — sanitized JSON summaries of the plan, ledger, and receipt status.
- `index.html`, `header.html`, and `snapshot.json` — navigation index, header, and SHA-256 content manifest.

### Portability, secrecy, and verification guarantees

- **Portable:** every path in the snapshot is relative. You can move or archive the snapshot folder to another directory or machine and run `architect-cli snapshot verify <snapshot-folder>` even after deleting `<workspace>/.aaf/` and `<workspace>/architecture/`.
- **Offline and `NOT_LIVE`:** every HTML page carries `<meta name="aaf-snapshot" content="NOT_LIVE">` and `data-aaf-marker="NOT_LIVE"` with zero scripts and zero external network references. A snapshot is for reading only — it is not a receipt and not a gate.
- **Secret-free:** secret-like paths (`.env`, `.env.*` except `*.example`, `*.pem`, `*.key`, `id_*`, `*credentials*`, and `secrets.json`) are classified by name only, never opened, and excluded. Credentials found in page text or state files are replaced with `[credential removed by the secret scanner]`.
- **Fail-closed typed errors:** unsafe destinations, symlinks/junctions, traversal, UNC/device paths, corrupt state files, or invalid inputs never succeed silently — they fail with typed errors (`ERR-SNAPSHOT-NO-RUN`, `ERR-SNAPSHOT-INSIDE-AAF`, `ERR-SNAPSHOT-NOT-EMPTY`, `ERR-SNAPSHOT-TIMESTAMP`, `ERR-UNAUTHORIZED-WRITE`, `ERR-STATE-CORRUPT`). See [FIRST_RUN.md](FIRST_RUN.md) and [RECOVERY.md](RECOVERY.md).
