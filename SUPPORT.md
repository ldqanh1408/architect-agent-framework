# Support

## Where to get help

- **Questions, setup help, and workflows:** Open a thread in [GitHub Discussions](https://github.com/ldqanh1408/architect-agent-framework/discussions).
- **Bug reports, harness integration issues, frame issues, and feature ideas:** Open an issue using the structured forms on [GitHub Issues](https://github.com/ldqanh1408/architect-agent-framework/issues/new/choose).
- **Security vulnerabilities:** Do **not** open a public issue. Follow [SECURITY.md](SECURITY.md) to file a [private security advisory](https://github.com/ldqanh1408/architect-agent-framework/security/advisories/new).

Before opening a bug report, run diagnostics in your project folder and include the redacted output (it never prints API keys):

```bash
architect-runtime doctor
```

---

## Documentation map

- **First-time install and `/architect-onboard`:** [ONBOARDING.md](ONBOARDING.md)
- **Step-by-step first run:** [docs/operator/FIRST_RUN.md](docs/operator/FIRST_RUN.md)
- **Error codes and recovery actions:** [docs/operator/RECOVERY.md](docs/operator/RECOVERY.md)
- **Host capability matrix and limits:** [docs/operator/HOST_LIMITS.md](docs/operator/HOST_LIMITS.md)
- **Data footprint, snapshots, and deletion:** [docs/operator/DATA.md](docs/operator/DATA.md)
- **Compatibility and SemVer guarantees:** [docs/reference/COMPATIBILITY.md](docs/reference/COMPATIBILITY.md)
- **Privacy and Rail A egress details:** [PRIVACY.md](PRIVACY.md)

---

## What is supported and what is not ([UNSUPPORTED.md](docs/operator/UNSUPPORTED.md))

### Supported in `1.0.x`
- **Platforms:** Windows 11 (Python `>= 3.12`) and Linux (Python `3.12` / `3.13`). macOS is currently `unverified`.
- **Harnesses:** All 12 shipped harness descriptors (`claude`, `dsh`, `antigravity`, `codex`, `cursor`, `omp`, `hermes`, `kilocode`, `openclaw`, `opencode`, `pi`, `generic`) are `supported_unverified` (`host_verified: false` until stored real-host T3 runs are published); Claude Code and DeepSeek Harness are the primary integration candidates.
- **Workspace operations:** Read-only inspection (`architect-runtime observe`, `architect-runtime verify`), structured in-chat interactions (`architect_ask_user` / `architect-runtime ask-user`), and portable offline snapshots (`architect-runtime snapshot export|verify`).

### Not supported in `1.0.0`
- **No web UI or HTTP server:** Interact through your coding host chat, `architect-runtime observe`, `architect-runtime verify`, and the Markdown files under `architecture/`.
- **Structured chat approvals:** Tree approvals use structured in-chat choices bound to the plan digest (`architect_ask_user`), never free-text replies.
- **No automatic migration of incompatible workspaces:** Incompatible workspace state fails closed with `ERR-WORKSPACE-SCHEMA-UNSUPPORTED` and leaves user files untouched. Back up the workspace and consult [Recovery](docs/operator/RECOVERY.md) before starting a new run.
- **No built-in skill marketplace or remote skill installer:** Register local frame folders explicitly with `architect-runtime config add skill-root <path>`.
- **No PDF/DOCX import, central cross-project index, or custom worker/reviewer model settings:** You can run AAF in as many separate project folders as you like (each isolated in its own `.aaf/`), without a global workspace list or cross-repo run; worker and reviewer models are managed by your host harness.
- **No telemetry service:** Nothing is collected or hosted remotely by AAF; see [PRIVACY.md](PRIVACY.md).
