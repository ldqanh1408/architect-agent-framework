# Onboarding: install once, then onboard a project

This guide is for an assistant helping a person set up AAF. Read [Install](docs/operator/INSTALL.md) and [Harness Onboarding](docs/operator/HARNESS_ONBOARDING.md) for host-specific steps. Explain any machine-level changes before applying them.

## 1. Identify the host

Check the host's session environment and the `detect_env_vars` in `contracts/harnesses/`. Claude Code commonly sets `CLAUDE_PLUGIN_ROOT` or `CLAUDE_PROJECT_DIR`. DSH commonly sets `DSH_SESSION_ID`. If detection is ambiguous, ask the person which host they use.

## 2. Install and register

Create a Python 3.12+ virtual environment and install the runtime as described in [Install](docs/operator/INSTALL.md).

- **Claude Code:** launch with `claude --plugin-dir <absolute-plugin-root>` from the activated environment. Ensure the plugin's `python3` resolves to an interpreter with the dependencies installed (on Windows, avoid the Microsoft Store `python3` alias).
- **DSH:** preview with `architect-runtime install --harness dsh --dry-run`. Show the diff to the person before running `architect-runtime install --harness dsh`. Restart DSH after installation. Undo with `architect-runtime install --harness dsh --uninstall`.
- **CodeGraph 1.6.5 (for source code projects):** Stage 1 requires CodeGraph `1.6.5` (`AAF_CODEGRAPH_BIN` or `PATH`); document-only workspaces do not need it. See [Install](docs/operator/INSTALL.md#source-code-harvesting).
- **Other hosts:** follow [Harness Onboarding](docs/operator/HARNESS_ONBOARDING.md) for the host's MCP or plugin configuration. All shipped descriptors are currently `supported_unverified` (`host_verified: false` until stored real-host T3 traces exist).

If DSH reports a conflict, show the person the issue and leave the existing entry untouched.

## 3. Check the project

Open the project folder in the configured host and run `/architect-onboard` if the host exposes the command. Otherwise run `architect-runtime --workspace <project> onboard --harness <id>` in a terminal. The default check is read-only.

## 4. Start documentation

In the host, run `/architect-design "Document the system architecture"` or follow the host guide for starting the workflow. Answer clarification prompts and review the structured tree approval before authoring.

## 5. Diagnose problems

Run `architect-runtime --workspace <project> doctor --harness <id>`. Review the output with the person. See [Recovery](docs/operator/RECOVERY.md) for reported errors and [Support](SUPPORT.md) for reporting issues.
