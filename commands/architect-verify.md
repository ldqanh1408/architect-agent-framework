---
description: Verify a finished run's gates and completion receipt offline, or run a brownfield code audit.
argument-hint: "[--code <dir>]"
---

# `/architect-verify` — verify run and receipt

## What this does

Verifies the Stage 4 gate and completion receipt offline without writing files, or audits a codebase against the architecture when `--code <dir>` is given.

## Steps

1. Run read-only verification:

   ```
   architect-runtime verify .
   ```

2. Report the gate status (`PASS` or `FAIL`) separately from the receipt status in plain words:

| Receipt status | Meaning |
|---|---|
| `VERIFIED` | Signature and covered evidence match the current workspace. |
| `MISSING` | No completion receipt exists yet; run `/architect-design` to finalize. |
| `INVALID` | Receipt payload is malformed or failed schema validation. |
| `INVALID_SIGNATURE` | Receipt signature failed; name the tampered fields and changed files. |
| `UNVERIFIABLE_KEY_UNAVAILABLE` | Workspace signing key is unavailable on this machine. |
| `STALE_GATE` | Sources or pages changed after signing; name the changed files and run `/architect-change`. |

3. To export or check a read-only sharing snapshot, use `architect-runtime snapshot export --out <dir>` and `architect-runtime snapshot verify <dir>`.
4. When `--code <dir>` is passed, perform a read-only brownfield audit comparing `<dir>` against `architecture/` and report gaps (see `exported_skills/architect-runtime/references/audit-protocol.md`). For deterministic gate criteria and independent critique details, see `exported_skills/architect-runtime/references/check-protocol.md` and `exported_skills/architect-runtime/references/review-protocol.md`.
5. End with what to do next based on the verification result.

## Show the user

Relay `user_view` (`headline`, `progress`, `needs_you`, `next`) in plain words. On tampered or stale results, name the exact changed files.
Show any follow-up requests as structured choices.
Never paste raw JSON, and never send the person to a file the runtime keeps for itself.

## If it fails

Relay the BLOCKED `user_view` and trailing `(code: ERR-...)`.
For damaged state, say "say *repair*; your pages are not touched".
