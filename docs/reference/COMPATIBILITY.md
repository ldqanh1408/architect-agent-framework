# Compatibility Promise (SemVer from 1.0.0)

Architect Agent Framework follows [Semantic Versioning 2.0.0](https://semver.org/spec/v2.0.0.html) starting with release `1.0.0`.

- **MAJOR (`X.0.0`)**: breaking change to any public surface listed below, or removal of a previously deprecated surface.
- **MINOR (`1.Y.0`)**: backward-compatible addition (new optional MCP/CLI argument, new optional schema field, new tool or verb, new page slot) or deprecation notice.
- **PATCH (`1.0.Z`)**: backward-compatible bug fix, security fix, or documentation update that does not break any public surface.

## 1. Public surfaces covered by SemVer

| Public surface | Breaking change means | Minor / compatible change |
|---|---|---|
| **MCP tool names, argument and result schemas (including `user_view`)** | Major version (`X+1.0.0`). Renaming or removing any of the 11 tools, changing required arguments or types, or removing/renaming `user_view` fields is breaking. | Adding a new tool, a new optional argument with a safe default, or a new optional result field. |
| **CLI verbs, flags, and exit codes** | Major version (`X+1.0.0`). Renaming or removing a subcommand verb, flag, positional choice, or changing exit code semantics is breaking. | Adding a new verb, optional flag, or subcommand action. |
| **Workspace state schema** | Major version (`X+1.0.0`). A `1.x` plugin reads every `1.x` workspace. A workspace written by a newer plugin is refused without modifying workspace bytes with `"update the plugin"` (`ERR-WORKSPACE-SCHEMA-UNSUPPORTED`). | Adding an optional field to an existing `v1`/`v2` workspace record while keeping `1.x` readability. |
| **Frame descriptor schemas (`skill-contract.yml`, `workspace-template.yml`)** | Major version (`X+1.0.0`). Removing or tightening required fields or changing `schema_version` patterns incompatibly is breaking. | Adding new optional fields is a minor version. |
| **Harness descriptor schema (`contracts/schemas/harness_descriptor.schema.json`)** | Major version (`X+1.0.0`). Breaking changes to `aaf-harness-descriptor/v18.1` required fields or types require a major bump. | Adding new optional fields (such as optional capability metadata) is minor. |
| **Page layout under `architecture/` (paths, ids)** | Major version (`X+1.0.0`). Removing or renaming canonical slot ids or paths in the skill-derived document tree (`contracts/schemas/document-tree.schema.json`) is breaking; the change loop preserves existing paths and ids. | Adding new conditional slots or aliases while preserving existing paths and ids. |

### 1.1 MCP tools and `user_view`
The 11 public MCP tools exposed by `architect-runtime mcp` are:
`architect_run_start`, `architect_run_step`, `architect_job_complete`, `architect_ask_user`, `architect_run_finalize`, `architect_runs_observe`, `architect_runs_control`, `architect_capabilities`, `architect_harness_probe`, `architect_doctor`, and `architect_skill`.

Every MCP tool result, CLI run command output, session-start hook output, and `doctor` report includes `user_view` with the stable keys `headline`, `progress`, `needs_you`, `next`, `command`, `files`, and `workspace` (plus optional `plan` when awaiting Stage 2 tree approval). When `needs_you` is non-null, its stable keys are `request_id`, `kind`, `why`, `text`, `options`, and `allow_text`.

### 1.2 CLI verbs, flags, and exit codes
The public CLI (`architect-runtime` / `architect-cli`) exposes 17 top-level verbs:
`ask-user`, `change`, `config`, `control`, `doctor`, `finalize`, `hook`, `install`, `mcp`, `observe`, `onboard`, `repair`, `skills`, `snapshot` (`export`, `verify`), `start`, `step`, and `verify`.

Exit code contract:
- `0`: success (`HEALTHY`, `VERIFIED`, `PASS`, `STARTED`/`STEPPED`/`FINALIZED`, or `SUCCESS`).
- `1`: domain, runtime, or verification failure (unverified run, unhealthy `doctor`, blocked/stopped/failed command, or `AafError`).
- `2`: invalid CLI usage/configuration arguments, missing snapshot action, invalid skill root/scaffold usage, or a `hook` blocking deny (`PreToolUse`: exit `2` on Claude Code; exit `0` with a JSON deny decision on stdout for DeepSeek Harness).

### 1.3 Workspace state and schema versions
Schema versions are independent of the product version (`1.0.0`) and change only when a file shape changes incompatibly:
- Workspace & control layout: `aaf-workspace-layout/v1`, `aaf-workspace/v1`, `aaf-workspace-profile/v1`, `aaf-harness-profile/v1`.
- Run & interaction state: `aaf-pipeline-fsm/v18.1`, `aaf-error-catalog/v1`, `aaf-interaction-request/v1`, `aaf-interaction-answer/v1`, `aaf-completion-receipt/v2`.
- Frame & skill-derived tree descriptors: `contracts/schemas/skill-contract-frame.schema.json`, `contracts/schemas/workspace-template-frame.schema.json`, `contracts/schemas/harness_descriptor.schema.json` (`aaf-harness-descriptor/v18.1`), skill-derived `document-tree` (`contracts/schemas/document-tree.schema.json`, `aaf-document-tree/v1`), and skill-derived `page-classes` (`contracts/schemas/page-classes.schema.json`, `aaf-page-classes/v1.0`).

A `1.x` plugin reads every `1.x` workspace. A workspace written by a newer plugin whose schema version exceeds what the installed build understands is refused cleanly in plain words (`"This folder was used with a newer version of the plugin; update the plugin"`) with `ERR-WORKSPACE-SCHEMA-UNSUPPORTED` and zero writes to the workspace. No silent migration runs automatically.

## 2. Deprecation policy

A public surface is never removed without warning:
1. **Mark deprecated in a minor release (`1.Y.0`)**:
   - `architect-runtime doctor` emits a warning naming the deprecated surface and its replacement.
   - GitHub release notes record the deprecation with the migration command or replacement.
2. **Keep working through the rest of the major line** (at least one full minor release).
3. **Remove only in the next major release (`2.0.0`)**, documented in the `2.0.0` release notes.

## 3. Surfaces outside the compatibility promise

Internal Python module layout, private functions, and helper signatures under `architect_framework/` are internal implementation details and may change between releases as long as all public CLI, MCP, hook, and contract surfaces above remain compatible.

## 4. Automated enforcement

`tests/test_public_surface.py` extracts the live MCP tool table, `user_view` schema, CLI parser verbs/flags/exit codes, workspace/frame/harness schema versions and required fields, and `architecture/` page paths and slot ids, and compares them against `tests/golden/public_surface.json`.

Any intentional change to a public surface fails `tests/test_public_surface.py` until `tests/golden/public_surface.json` is updated in the same PR so reviewers can inspect the exact diff and verify whether a minor or major version bump is required.
