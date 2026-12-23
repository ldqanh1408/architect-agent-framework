# Upgrade and removal

This guide complements [`ROLLBACK.md`](ROLLBACK.md) and documents how upgrades treat in-progress
workspaces, completion receipts across builds, and clean removal (`1.0.0` is the initial release).

## What an upgrade does to a workspace in progress

An upgrade is: stop the host session, run `install.py` against the same `--dest` with `--force`,
start the host again. What that does to the project:

- **Installation files and host registration:** the installer places the bundle and environment under `<dest>`, records the installation in `install.json`, and runs workspace checks. It also writes `mcp.json` for host configuration. Register the host separately as described in [Install](INSTALL.md). DSH registration updates its home patch and may create a backup.
- **Workspace files:** the runtime stores state under `.aaf/` and writes approved pages and `RUN-REPORT.md` under `architecture/`. Signing keys are stored in the per-user key store. Workspace configuration and optional secrets can also be written when explicitly configured. See [Data Retention](DATA_RETENTION.md) for the full footprint.
- **A run in progress is stopped, not migrated.** The installer's documented precondition is that
  the host session is stopped first. A workspace with a live run should have `architect-cli control
  stop` run before upgrading; a run stopped that way resumes with `architect-cli control resume`.
- **`.aaf/` survives the upgrade untouched.** If the new build cannot read the state, it reports the problem without rewriting it. Back up the workspace and consult [Recovery](RECOVERY.md).
- **`--force` replaces installation files.** The installer rebuilds `bundle/` and `env/` and updates its records. Keep unrelated files outside those directories.
  Without `--force`, a second run against an existing installation is refused with exit code 3, so
  an accidental upgrade cannot half-replace a working environment.
- **The dependency environment is rebuilt, not patched.** The lock is either fully satisfied or the
  install fails and rolls back; there is no partially upgraded environment.

## A receipt from a different build

A receipt records the revision and digests of the build that produced it. Two rules, and the second
is the one that matters when builds differ:

- **An unchanged build verifies normally.** The receipt is checked against the bytes it names.
- **A receipt from a different build is refused, not upgraded in place.** Re-verifying it against the
  new build would be claiming the new build did work it did not do. The move is to re-run the work
  on the new build; `docs/operator/RECOVERY.md` names the commands.
- **The installed interpreter is what runs the product.** `install.json` records the interpreter
  path, and every later step uses it, so a host that starts `python` from `PATH` is not running the
  installed build. `install.py` prints the exact command at the end of a successful install.

## Removing the product

```text
rm -rf <install-root>            # POSIX
Remove-Item -Recurse <install-root>   # PowerShell
```

- Remove the host registration using the host's plugin removal process or, for DSH, `architect-runtime install --harness dsh --uninstall`.
- Remove the install directory when it is no longer needed. Keep `.aaf/` to retain workspace history, or back it up before removing it. Generated `architecture/` pages remain in the workspace.
- Per-user settings and signing keys may remain. See [Data Retention](DATA_RETENTION.md) for their locations and cleanup guidance.
