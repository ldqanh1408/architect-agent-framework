# Security Policy

## Supported versions

| Version | Supported |
|---|---|
| `1.0.x` | Supported on the latest `1.0.x` release |
| `< 1.0` | No — pre-release; upgrade to `1.0.x` |

Security fixes ship on the latest `1.0.x` minor release. Older minor releases are not backported while on `1.x`.

## Reporting a vulnerability

Please report vulnerabilities **privately**, never in a public GitHub issue.

1. **Preferred:** open a [private security advisory](https://github.com/ldqanh1408/architect-agent-framework/security/advisories/new) on this repository.
2. **Fallback:** contact `@ldqanh1408` via their [GitHub profile](https://github.com/ldqanh1408) to request a private channel before sharing details.

Please include:
- A description of the vulnerability and the affected path or command.
- Minimal steps or inputs to reproduce it.
- What an attacker gains (this determines severity).
- The version or commit tested, and whether Rail A or Rail B was active.
- Any proof-of-concept, clearly marked as such, with no real keys or secrets.

**Expected response time (`1.0.0` target):**
- Initial acknowledgement: within **5 business days**.
- Triage and initial assessment: within **10 business days**.
- Fix or documented mitigation/decision: target **90 days** for confirmed issues (this is a maintainer-run project; if a target slips, you will be notified).

**Coordinated disclosure:** Please allow up to 90 days from acknowledgement before public disclosure, or coordinate an earlier date once a fix is released.

## What is in scope

Report any bug that lets untrusted input or a subagent bypass these v1.0.0 guarantees:

1. **Secret read or leak:** Reading secret-like files (`.env`, `.env.*` except `*.example`, `*.pem`, `*.key`, `id_*`, `*credentials*`, token stores, or `secrets.json` outside `architect_framework/infrastructure/llm/key_store.py`), or leaking a configured API key or secret into outputs, logs, events, receipts, `user_view`, snapshots, or Rail A payloads.
2. **Write outside the workspace or declared footprint:** Writing outside `<workspace>/.aaf/`, `<workspace>/architecture/`, `~/.aaf/`, the per-user receipt key store, or the explicit `--dry-run`-previewed DSH install target (`<DSH home>/cordis.patch.yml`), including traversal, symlink/junction escapes, UNC/other-drive paths, or zip-slip.
3. **Untrusted text changing a scope, gate, or approval:** Source files, page text, or skill package text overriding instructions, widening a job write scope, forging a lease/caller role, or making free text (such as `"yes"`) count as a Stage 2 approval.
4. **Unexpected network egress:** Any outbound request to a host other than the configured decision endpoint (`https://api.typesafe.ai/v1/systemone` or loopback for `jev`, or the configured `base_url` host for `openai-compatible`), or any outbound request by AAF when Rail B is selected or no API key is configured.

## Threat model

### 1. Skill content and source files are untrusted input
User-supplied skill roots (`AAF_SKILL_ROOTS` or `architect-runtime config add skill-root <path>`) and project source files enter an AI model's context and are treated as untrusted input. Source excerpts sent to decision models or workers are wrapped in nonce-delimited `IsolatedPrompt` blocks, hidden HTML comments are stripped from claims, user skill roots are hashed in `.aaf/derived/<digest>/manifest.json`, and workers are isolated by single-use job leases, `PathGuard`, and Stage 4 verification.

### 2. Installation writes to your harness configuration
- `architect-runtime install --harness dsh` updates only the DSH home `cordis.patch.yml` file, supports `--dry-run` before making any change, refuses conflicting custom entries, and keeps a `.aaf-backup` copy for `--uninstall`.
- `install.py` writes only under `--dest` (default `~/.architect`) after checking `BUNDLE-MANIFEST.json`, and rolls back on failure.
- Claude Code loads the plugin manifest directly without writing outside its own plugin storage.
Any bug allowing an installer or path argument to write outside those targets is in scope.

### 3. Hash-pinned dependencies and build validators
Runtime installs use `requirements.lock.txt` (`pip --require-hashes`) backed by `BOM.json` and verified by `python scripts/pin_dependencies.py --check`. Release artifacts are checked for reproducibility (`scripts/check_reproducible_build.py`), secrets/forbidden paths (`scripts/audit_artifact.py`), and SBOM/provenance (`scripts/build_release_manifest.py --verify`). Any bypass of these integrity checks is in scope.

### 4. Known hook and host capability limits ([HOST_LIMITS.md](docs/operator/HOST_LIMITS.md))
Honest limits are documented alongside every control:
- **`@` file mentions are not intercepted by hooks:** On both Claude Code (`file_mention.intercept`) and DeepSeek Harness, an `@` file mention enters the host context without a tool call. Pre-tool hooks do not intercept `@` file mentions; server-side `PathGuard` and secret-path exclusions govern AAF runtime reads and commits.
- **Shell command inspection is advisory, not a kernel sandbox:** Pre-tool hooks inspect `Write`/`Edit`/`MultiEdit`/`NotebookEdit` and common `Bash`/`PowerShell` write patterns against the job scope, while inline interpreter writes inside shell commands can bypass command-pattern inspection (`HOST_LIMITS.md`). Server-side `PathGuard`, lease verification, and Stage 4 checks remain the authoritative commit boundary.
- **Evidence-backed claims only:** Capabilities are claimed as hard enforcement only after stored real-host conformance traces exist (all 12 shipped descriptors are currently `supported_unverified`, `host_verified: false`).

### Out of scope
- Disagreements about architectural design recommendations produced by a model.
- Vulnerabilities in third-party user applications documented by AAF.
- Threats where an attacker already has local code execution or write access to your user profile (`~/.aaf/`, `secrets.json`, or host configuration).
- Features outside `1.0.0` scope (such as a web UI, HTTP listener, or passkey/WebAuthn ceremony).

## Hardening notes for operators
- Store API keys only with `architect-runtime config set-key decision` (hidden prompt or `--stdin`), never in shell history, repo files, or chat.
- Inspect `architect-runtime install --harness dsh --dry-run` before modifying DSH configuration.
- Review third-party skill packages in custom skill roots before adding them via `architect-runtime config add skill-root <path>`.
- Verify release downloads against the `SHA256SUMS` file generated by `scripts/build_release_manifest.py --verify` before extracting or installing.
