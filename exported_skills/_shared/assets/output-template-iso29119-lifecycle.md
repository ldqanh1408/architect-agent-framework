---
generated: true
primary_layer: "content"
produced_by: "{{PRODUCED_BY}}"
run: "{{RUN_ID}}"
source_digest: "{{SOURCE_DIGEST}}"
source_hashes: []
last_reviewed: "{{LAST_REVIEWED_YYYY_MM_DD}}"
review_cycle_days: 90
ssot_topic: "{{SSOT_TOPIC}}"
authority_role: "canonical"
diataxis_quadrant: "reference"
---
# {{ISO29119_ARTIFACT_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Scope & Verdict:** {{ISO29119_TEST_LIFECYCLE_SCOPE_AND_EXCLUSIONS}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This software testing lifecycle artifact aligns strictly with ISO/IEC/IEEE 29119-1:2022 (Concepts and Definitions), ISO/IEC/IEEE 29119-2:2021 (Test Processes -- Organizational, Test Management, and Dynamic Testing), ISO/IEC/IEEE 29119-3:2021 (Test Documentation -- Policy, Strategy, Plan, Status Report, and Completion Report), ISO/IEC/IEEE 29119-4:2021 (Test Techniques), and ISO/IEC/IEEE 29119-5:2024 (Keyword-Driven Testing). Jurisdictional audit retention or regulated validation schedules are never hardcoded here; bind regional overlays solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context & Test Process Governance {#context}

| Attribute | Value | Provenance |
|---|---|---|
| ISO/IEC/IEEE 29119 Doc Class | {{ISO29119_DOC_CLASS}} (`iso29119-test-policy.md`, `iso29119-test-strategy.md`, `iso29119-test-status-report.md`, `iso29119-test-completion-report.md` -> `diataxis_quadrant: "reference"`; `iso29119-release-test-plan.md` -> MANDATORY override `diataxis_quadrant: "how-to"`) | {{PROVENANCE_CLASS}} |
| System Under Test (SUT) | `{{SUT_NAME_AND_VERSION}}` | observed |
| TDM / TEM Environment Ref | `{{TDM_TEM_ENV_REF}}` | observed |
| Risk-Based Testing Baseline | {{RISK_BASELINE}} | {{PROVENANCE_CLASS}} |
| Test Manager / Approver | {{TEST_APPROVER}} | {{PROVENANCE_CLASS}} |
| As-Of Review Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

## Test Strategy, Coverage & Exit Decisions {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `TEST-*` and `REQ-*`).

### Mandatory Diataxis Quadrant Override by Target Slot

When instantiating `04-delivery/01-quality/iso29119-release-test-plan.md`, authors MUST override frontmatter `diataxis_quadrant` from `"reference"` to `"how-to"`; instantiating it verbatim as `"reference"` fails both `check_output_docs.py --strict` and `check_docs_antirot_v2.py --strict`.

| Target Task SSOT Slot | ISO/IEC/IEEE 29119 Deliverable | Mandatory `diataxis_quadrant` |
|---|---|---|
| `04-delivery/01-quality/iso29119-test-policy.md` | Test Policy | `"reference"` |
| `04-delivery/01-quality/iso29119-test-strategy.md` | Organizational Test Strategy | `"reference"` |
| `04-delivery/01-quality/iso29119-release-test-plan.md` | Release Test Plan | `"how-to"` (override required) |
| `04-delivery/01-quality/iso29119-test-status-report.md` | Test Status Report | `"reference"` |
| `04-delivery/01-quality/iso29119-test-completion-report.md` | Test Completion Report | `"reference"` |

### ISO/IEC/IEEE 29119-2/4 Test Level & Entry/Exit Criteria

| Test Level | Design Technique (29119-4) | Entry Criteria | Quantitative Exit Threshold (Coverage / Defect Ceiling) | Suspension / Resumption Trigger |
|---|---|---|---|---|
| {{TEST_LEVEL}} | {{DESIGN_TECHNIQUE_29119_4}} | {{ENTRY_CRITERIA}} | {{QUANTITATIVE_EXIT_THRESHOLD}} | {{SUSPENSION_RESUMPTION_TRIGGER}} |

### Alternatives Rejected & What Breaks If Violated

| Option | Why Rejected | What Breaks If Violated | Reversal Trigger |
|---|---|---|---|
| {{REJECTED_OPTION}} | {{REJECTION_RATIONALE}} | {{WHAT_BREAKS_IF_VIOLATED}} | {{REVERSAL_TRIGGER}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded Test Artifact | `<= 350L` / `<= 2500` tok | `canonical` | Task SSOT slots `04-delivery/01-quality/iso29119-*.md` (set `diataxis_quadrant: "how-to"` on `iso29119-release-test-plan.md`); `allowed_on_domain_seams: false` under `02-domains/.../{module}/` |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Must list every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## Test Items, Environments & Incident Interfaces {#interfaces}

### Traceable Test Items, Oracles & TDM/TEM Bindings

| Test Item ID [{{STABLE_ID}}] | Scope & Requirements Ref | Test Data Policy (Synthetic / Masked) | Execution Environment | Automated Oracle Command | Owner |
|---|---|---|---|---|---|
| `{{TEST_ITEM_ID}}` | {{SCOPE_AND_REQ_REF}} | {{TEST_DATA_POLICY}} | `{{EXECUTION_ENV_ID}}` | `{{AUTOMATED_ORACLE_CMD}}` | {{TEST_ITEM_OWNER}} |

### Provenance & Anti-Rot Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{CONTROLLED_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

## Risks, Coverage Gaps & Open Unknowns {#risks}

Record each entry as Failure Mode -> Detection Signal -> Mitigation / Rollback alongside accountable owner and blocker code.

| Test Risk Ref | Deferred Coverage / Environment Contention / Flakiness | Residual Risk & Compensating Gate | Owner | Blocker Code (if open) |
|---|---|---|---|---|
| `{{RISK_REF}}` | {{COVERAGE_OR_ENV_GAP_DETAIL}} | {{COMPENSATING_TEST_GATE}} | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & Test Completion Gate {#verification}

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Test Suite & Coverage Gate | `{{TEST_SUITE_VERIFY_CMD}}` | {{EXIT_CODE_SUITE}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
