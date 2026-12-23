# Rollback

How to withdraw a release build, verify checksums, and restore a previous known-good installation cleanly.

**What a rollback is not.** It is not `architect-cli repair`, which fixes one damaged workspace and
stops a run safely (see [`RECOVERY.md`](RECOVERY.md)). A rollback changes which *build* users are
running. The two are independent: a workspace repaired after a rollback is a healthy workspace on
another build.

## When to roll back

Roll back when the released artefact cannot be trusted or cannot be made to work, and staying on it
costs users more than moving back. Concretely:

| Signal | Threshold | Evidence |
|---|---|---|
| A release end-to-end journey fails on the released artefact and not on the previous one | one journey, at its declared tier | the failing run in the evidence folder |
| `doctor` reports a status other than `HEALTHY` after a clean install | a reproduction on a clean machine | the install log and `install.json` |
| A security-relevant defect in a bundled dependency | any known high finding | the audit row that found it |
| The bundle or wheel checksum does not match the published one | any mismatch | the downloaded file and the published `.sha256` |

A defect that only affects new work, with a documented workaround, is a patch, not a rollback.

## What is being rolled back

Both artefacts carry the version, and both must move together:

- the plugin bundle: `dist/architect-agent-framework-plugin-<version>.zip` with its `.zip.sha256`;
- the wheel: `dist/architect_agent_framework-<version>-py3-none-any.whl` with its `.whl.sha256`;
- the dependency lock the installer reads: `requirements.lock.txt`, with `BOM.json` beside it.

The lock moves with the build. A previous bundle installed against a newer lock is a mixed state
this procedure does not support, so `install.py` records the lock it used in `install.json` and a
rollback re-installs rather than reusing an environment.

## The procedure

Run from the product repository unless a step says otherwise. Every step is checkable; none of them
guesses.

1. **Stop the bleeding.** Withdraw the artefact so nobody new installs it.

   ```text
   gh release edit <tag> --draft          # or delete, if the tag itself is wrong
   ```

   Record the time and the command in the incident record. Users who already installed are not
   helped by this step; steps 2 to 4 are for them.

2. **Name the previous good build.** Select the previous release tag whose clean-machine install and `doctor` checks passed.

   ```text
   git log --oneline --decorate -n 10 VERSION
   git show <previous-tag>:requirements.lock.txt | head -1
   ```

3. **Verify what you are restoring, before installing it.**

   POSIX:

   ```text
   sha256sum -c architect-agent-framework-plugin-<previous>.zip.sha256
   sha256sum -c architect_agent_framework-<previous>-py3-none-any.whl.sha256
   ```

   PowerShell (compare the hash printed with the contents of each `.sha256` file):

   ```powershell
   Get-FileHash -Algorithm SHA256 architect-agent-framework-plugin-<previous>.zip
   Get-FileHash -Algorithm SHA256 architect_agent_framework-<previous>-py3-none-any.whl
   Get-Content architect-agent-framework-plugin-<previous>.zip.sha256, architect_agent_framework-<previous>-py3-none-any.whl.sha256
   ```

   A checksum that does not match ends the rollback: what you have is not the build that passed.

4. **Reinstall the previous build into a fresh destination.** The installer refuses an existing
   installation unless told to replace it, and replacing is what a rollback needs.

   ```text
   python install.py --agent <host> --workspace <project> \
     --bundle dist/architect-agent-framework-plugin-<previous>.zip \
     --lock requirements.lock.txt --dest <install-root> --force
   ```

   Read `install.json` afterwards: `doctor_status` must be `HEALTHY`, `onboard_status` must be
   `SUCCESS`, and `lock_hashes` must be non-zero. A rollback that leaves the user on a health-check
   failure is worse than the build it replaced.

5. **Update `VERSION` and resync the standalone landing repository** (if deployed) so the published documentation site matches the restored release version.

6. **Publish an advisory** naming the version withdrawn, the version to install, the symptom, and
   what a user with an affected workspace should do. Do not name a cause you have not established.

7. **Record the result** in the incident file: which build was withdrawn, which was restored, the
   checksums of both, the machine and platform the restore was verified on, and the result of the
   `doctor` run. An unrecorded rollback is indistinguishable from an outage.

