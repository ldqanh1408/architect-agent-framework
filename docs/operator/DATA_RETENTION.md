# Data, Storage Layout, and Retention

Architect separates user-owned architecture documents from runtime state, secrets, signing keys, and offline snapshots.

## 1. Project sources and generated pages

- **Project sources:** your repository code, schemas, configs, diagrams, and markdown briefs are read-only inputs.
- **Generated pages (`architecture/**`):** onboarding and installation checks preserve existing pages. Authoring and change runs can update approved pages. Back up pages before modifying a workspace.
- **`architecture/RUN-REPORT.md`:** regenerated deterministically on every `finalize` (whether `VERIFIED` or `NOT VERIFIED`) and covered by `report_sha256` inside the signed completion receipt. Do not edit it by hand (`architect-runtime verify` flags hand edits as invalid/tampered).

## 2. Workspace runtime store (`.aaf/`)

Defined authoritatively in `contracts/workspace-layout.yml`. Created on the first `start` (or `config set ... --here` / `config set-key ... --here`). It includes a `.aaf/.gitignore` containing `*` so runtime state is excluded from git.

| Path / area | Purpose | Retention & lifecycle |
|---|---|---|
| `pipeline-state.json`, `run.lock`, `run_state_seal.json`, `events.jsonl`, `runs/index.json` | Canonical run FSM state, lock, integrity seal, event journal, and run index | Retained across runs; repaired via `architect-runtime repair` if corrupt |
| `run_fsm_state.json`, `stage-execution.json`, `checkpoint.json`, `traceability-graph.json`, `blocked/*.json` | Derived projections rebuilt from canonical state | Safe to quarantine and rebuild automatically via `repair` |
| `derived/<catalog_digest>/` | Pinned skill catalog derivation (`manifest.json`, `catalog.json`, `skeleton.json`, `inputs.json`, `outputs.json`) | Written once per `catalog_digest`; immutable for reproducibility |
| `source-inventory.json`, `source-snapshot.json`, `source-units.json`, `project-passport.json`, `canonical-architecture-ledger.json`, `coverage-ledger.json`, `tree-preview.json`, `page-lineage.json`, `change-ledger.json` | Stage 0–3 evidence, source snapshots, plan tree, and change lineage | Retained for `verify` and `change detect` / `impact` / `reopen` |
| `leases.json`, `jobs/*.json`, `waves/`, `reviews/` | Subagent job leases and review records | Leases default to `600` seconds TTL (`LEASE_TTL_S`) and `3600` seconds hard max (`LEASE_MAX_TOTAL_S`); stale/used/revoked records remain for audit until a new job overwrites or `repair` rebuilds |
| `completion-receipt.json`, `receipts/*.json` | Active completion receipt and historical `SUPERSEDED` receipts | Retained across re-runs so prior receipts can be checked with `architect-runtime verify --receipt-id <id>` |
| `code-index/` | Temporary mirror of code files (`<= 4 MiB`) indexed by CodeGraph (`CODEGRAPH_DIR=.cg_aaf`) | Rebuilt per harvest inside `.aaf/code-index/`; never writes `.codegraph/` in the repo or home directory |
| `quarantine/<timestamp>/` | Corrupt runtime files moved aside by `architect-runtime repair` | Never deleted automatically; kept for forensics |
| `config.json`, `secrets.json` | Workspace-scoped rail/model config and API keys (`--here`) | `secrets.json` is written atomically with owner-only permissions (`0600` POSIX / owner ACL on Windows); ignored by `KeyStore` if readable by others |
| `keys/` | Public halves of workspace signing keys | Public verification keys only; private keys live outside the workspace |

## 3. Machine- and user-level data outside the workspace

- **User config & secrets:** `~/.aaf/config.json` and `~/.aaf/secrets.json` (written by `config set` / `config set-key` without `--here`). Protected with owner-only permissions and never echoed by `config` or `doctor`.
- **Signing key store:** private signing keys are stored outside the workspace (overridable with `AAF_KEY_STORE`; never inside `.aaf/`). If a verification runs on a machine without that key store, `architect-runtime verify` reports `UNVERIFIABLE_KEY_UNAVAILABLE` and never invents a new key.
- **Installer destination (`--dest`, default `~/.architect`):** holds `bundle/`, `env/`, `install.json`, and `mcp.json`. Replaced only on `install.py --force` (which touches `bundle/` and `env/` only).
- **DSH home patch:** `$DSH_HOME/cordis.patch.yml` (default `~/.dsh/cordis.patch.yml`) plus `<patch>.aaf-backup` created on first `architect-runtime install --harness dsh`. Removed cleanly by `architect-runtime install --harness dsh --uninstall`.

## 4. Offline snapshots (`NOT_LIVE`)

Export a read-only, credential-redacted snapshot outside `.aaf/`:

```bash
architect-runtime --workspace <dir> snapshot export --out <empty-dir>
architect-runtime snapshot verify <empty-dir>
```

- Refuses to write inside `.aaf/` (`ERR-SNAPSHOT-INSIDE-AAF`) or into a non-empty directory (`ERR-SNAPSHOT-NOT-EMPTY`), or when no run exists (`ERR-SNAPSHOT-NO-RUN`).
- Replaces detected credentials with `[credential removed by the secret scanner]`.
- Every page carries `NOT_LIVE`; `snapshot.json` records `is_receipt: false` and `is_gate: false`.

## 5. Retention, archiving, and cleanup

The runtime never runs background TTL deletion on workspaces, receipts, or quarantined files. Retention is explicit:

- **Quarantined state:** `architect-runtime repair` moves corrupt files into `.aaf/quarantine/<timestamp>/` instead of deleting them; you may remove old timestamped quarantine folders after verifying recovery.
- **Incompatible state:** the runtime leaves unrecognized state untouched. Back up `.aaf/` before taking any recovery action.
- **Resetting a workspace's runs:** deleting `.aaf/` removes all saved run history, snapshots, and receipts for that workspace while preserving `architecture/**` and your source files.
- **Removing a machine install:** run `architect-runtime install --harness dsh --uninstall` (if DSH was registered) and delete the `--dest` install directory (`~/.architect` by default).
