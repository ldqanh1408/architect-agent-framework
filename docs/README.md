# Architect Agent Framework Documentation (1.0.0)

Documentation for operators, skill authors, and contributors using the public Architect Agent Framework runtime.

## User & Operator Guides

- [FAQ](operator/FAQ.md) — what AAF does, cost, host selection, data and verification.
- [User Guide — Working from Chat](USER_GUIDE.md) — chat commands, structured plan approval, `architecture/RUN-REPORT.md`, and incremental changes.
- [Install](operator/INSTALL.md) — isolated installation (`install.py`), building the wheel (`package_wheel.py`), and building the plugin bundle (`build_plugin_bundle.py`).
- [First Run](operator/FIRST_RUN.md) — end-to-end walkthrough of `onboard`, `start`, `ask-user`, `observe`, `finalize`, `verify`, `change`, and `snapshot`.
- [Harness Onboarding](operator/HARNESS_ONBOARDING.md) — machine install, workspace detection, and `/architect-onboard` across all 12 harness descriptors.
- [Host Limits](operator/HOST_LIMITS.md) — declared dispatch, hook coverage, write-guard scope, and honest unverified boundaries.
- [Support Matrix](operator/SUPPORT_MATRIX.md) — host conformance status table, Python/OS matrix, and Claude Code vs. DSH capability profiles.
- [Rail & Decision Model Configuration](operator/RAIL_CONFIGURATION.md) — Rail A (`jev` / `openai-compatible`), Rail B reviewer/human fallback, precedence, and API key management.
- [Data, Storage Layout, and Retention](operator/DATA_RETENTION.md) — user-owned `architecture/**` pages, `.aaf/` state layout, signing key store, and quarantine retention.
- [Data Retention, Deletion, and Offline Snapshots](operator/DATA.md) — write footprint, manual deletion steps, and portable `NOT_LIVE` snapshot export/verify.
- [Recovery](operator/RECOVERY.md) — diagnosing blocked runs, repairing workspace state (`repair`), and full `ERR-*` catalog lookup.
- [Upgrade and Removal](operator/UPGRADE.md) — upgrading isolated installs, handling receipt/layout versions, and clean removal.
- [Rollback](operator/ROLLBACK.md) — verifying `.sha256` checksums and restoring an earlier build cleanly.
- [Not Supported](operator/UNSUPPORTED.md) — explicit non-goals, unavailable features, and experimental harness boundaries.

## Reference & Contributor Guides

- [Frame & Skill Root Authoring Guide](reference/AUTHORING.md) — Agent Skills Contract `2.2`, scaffolding custom domains/tasks, variants, frame interactions, and local validation.
- [Compatibility Promise (SemVer from 1.0.0)](reference/COMPATIBILITY.md) — public MCP tools, CLI verbs/exit codes, workspace & frame schemas, deprecation policy, and snapshot testing.
- [Architecture Overview](contributor/ARCHITECTURE.md) — clean 4-layer runtime architecture, `start -> step -> dispatch -> job_complete -> finalize` loop, and repository map.
- [Releasing Architect Agent Framework](contributor/RELEASING.md) — local reproducible build checks, SBOM/provenance generation, artifact audit, and release tagging steps.
