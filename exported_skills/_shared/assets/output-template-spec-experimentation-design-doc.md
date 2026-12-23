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
# {{EXPERIMENT_DESIGN_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Scope & Verdict:** {{EXPERIMENT_HYPOTHESIS_AND_CAUSAL_BOUNDARY}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This decision-science experimentation design specification defines pre-registered statistical power analysis, Sample Ratio Mismatch (SRM) Chi-Square gating, CUPED pre-period variance reduction, sequential peeking guards, and switchback causal designs. It aligns with ISO 3534-1/3 (Statistical Vocabulary and Design of Experiments) and ISO/IEC 42001 (Evidence-Based Model Governance). National or regional privacy or consumer-protection statutes are never hardcoded here; jurisdictional rules bind solely at runtime via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context & Scope {#context}

| Attribute | Value | Provenance |
|---|---|---|
| Experiment ID | `{{EXPERIMENT_ID}}` | {{PROVENANCE_CLASS}} |
| Specification Mode | `{{SPEC_MODE}}` (`experiment` / `hybrid`) | {{PROVENANCE_CLASS}} |
| Randomization & Analysis Unit | `{{RANDOMIZATION_UNIT}}` / `{{ANALYSIS_UNIT}}` | {{PROVENANCE_CLASS}} |
| Owner Fitness Prefix | `{{OWNER_FIT_PREFIX}}` (`EXPC-FIT-*`) | observed |
| Authoritative Schema | `_shared/schemas/experiment-or-spec.schema.json` | observed |
| Assignment & Telemetry Log Ref | `{{ASSIGNMENT_LOG_REF}}` | {{PROVENANCE_CLASS}} |
| Jurisdiction Overlay | {{JURISDICTION_OVERLAY_REF_OR_NONE}} | {{PROVENANCE_CLASS}} |
| As-Of Audit Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

## Power, SRM, CUPED & Causal Design Decisions {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `EXP-*` and `EVAL-*`, or `EXP-*` and `METRIC-*`).

| Decision ID | Policy / Invariant Rule | Quantitative Bound / Trigger | Approver |
|---|---|---|---|
| `{{DECISION_ID}}` | Pre-register two-sided Type I error (`alpha`), statistical power (`power`), MDE, and cluster design effect (`DEFF`) using exact normal quantiles (`statistics.NormalDist`) prior to launch | `alpha = {{ALPHA_VALUE}}` (`0.0001..0.25`); `power = {{POWER_VALUE}}` (`>= 0.80`, schema `0.5..0.9999`); `MDE = {{MDE_VALUE}}` | {{APPROVER_ROLE}} |
| `{{DECISION_ID_SRM}}` | Gate every readout on exact multi-arm Chi-Square SRM survival function `chi2_sf(chi2, df)` computed via regularized upper incomplete gamma `igamc(df/2, chi2/2)` | `len(srm_expected_ratios) >= 2`; `sum(ratios) == 1.0` (`+/- 1e-6`); halt readout fail-closed if `p < 0.001` | {{APPROVER_ROLE}} |
| `{{DECISION_ID_CUPED}}` | Restrict CUPED covariates strictly to pre-assignment windows (`t < t_assign`) fitted on pooled pre-period data; ban post-treatment variables | `0` post-treatment covariates in `cuped_preperiod_covariates[]`; pre-period window `{{PREPERIOD_DAYS}}` d | {{APPROVER_ROLE}} |
| `{{DECISION_ID_SEQ}}` | Enforce explicit peeking discipline (`always-valid-msprt` / `alpha-spending-lan-demets` / `fixed-horizon-strict`) and switchback washout windows when SUTVA is violated | `peeking_guard = {{PEEKING_GUARD_MODE}}`; `msprt_sequential_enabled = {{MSPRT_ENABLED}}`; washout `>= {{WASHOUT_MIN}}` min | {{APPROVER_ROLE}} |

### Alternatives Rejected & What Breaks If Violated

| Option | Why Rejected | What Breaks If Violated | Reversal Trigger |
|---|---|---|---|
| {{REJECTED_OPTION}} | {{REJECTION_RATIONALE}} | {{WHAT_BREAKS_IF_VIOLATED}} | {{REVERSAL_TRIGGER}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded Design Doc | `<= 350L` / `<= 2500` tok | `canonical` | Task SSOT slot only; `allowed_on_domain_seams: false` under `02-domains/.../{module}/` |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Must list every shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Flat 1-level sibling `<shard_dir>/01-<slug>.md` (`shard_dir` has no leading `NN-`, H1-H3 max) |

## Power Analysis, SRM Gate, CUPED & Switchback Interfaces {#interfaces}

Every structured artifact under `**/31-decision-science/*.{json,yaml}` maps 1:1 to `_shared/schemas/experiment-or-spec.schema.json`.

### Power Analysis & Primary / Guardrail Metric Matrix

| Metric Role | Metric Definition | Baseline Mean / Stddev | Alpha / Power / MDE | Required N per Arm & Multiplicity Rule |
|---|---|---|---|---|
| Primary OEC | `{{PRIMARY_METRIC_NAME}}` | `{{BASELINE_MEAN}}` / `{{BASELINE_STD}}` | `alpha={{ALPHA_VALUE}}`, `power={{POWER_VALUE}}`, `MDE={{MDE_VALUE}}` | `N={{REQ_N_PER_ARM}}`; cluster `DEFF={{CLUSTER_DEFF}}`; min duration `{{MIN_DAYS}}` d |
| Guardrail Metric | `{{GUARDRAIL_METRIC_NAME}}` | `{{GUARDRAIL_BASELINE}}` | Non-inferiority margin `{{NI_MARGIN}}` | Holm-Bonferroni family-wise error control across `{{GUARDRAIL_COUNT}}` guardrails |

### Sample Ratio Mismatch (SRM) & CUPED Pre-Period Gate

| Check | Schema Field | Configured Specification | Deterministic Failure / Halt Condition |
|---|---|---|---|
| Expected Arm Ratios | `srm_expected_ratios[]` | `{{SRM_EXPECTED_RATIOS}}` (each in `0.01..0.99`, `sum == 1.0`) | Reject spec if `< 2` arms or ratio sum deviates `> 1e-6` |
| Observed Arm Counts & Chi-Square | `srm_observed_counts[]` | `{{SRM_OBSERVED_COUNTS}}`; `df = k - 1`; exact `chi2_sf` via `igamc` | Fail-closed halt on SRM Chi-Square imbalance whenever `p_value < 0.001` |
| CUPED Pre-Period Covariates | `cuped_preperiod_covariates[]` | `{{CUPED_COVARIATES_LIST}}`; `Y_cuped = Y - theta * (X_pre - mean(X_pre))` | Reject any covariate with timestamp `>= t_assign` (post-treatment CUPED leakage) |

### Sequential Testing & Switchback Causal Design Contract

| Design Dimension | Schema Field / Parameter | Configured Setting | Estimator & Validity Invariant |
|---|---|---|---|
| Peeking & Early Stopping | `peeking_guard` / `msprt_sequential_enabled` | `{{PEEKING_GUARD_MODE}}` / `{{MSPRT_ENABLED}}` | Fixed-horizon p-values forbidden during active interim peeks or underpowered sample sizes (`power < 0.80`) |
| Switchback Block & Washout | Temporal/spatial cluster schedule | Block length `{{BLOCK_LEN_MIN}}` min (`>= 2x` carryover); washout `{{WASHOUT_MIN}}` min | Exclude washout intervals from treatment contrast; compute cluster-robust / HAC standard errors |
| Heterogeneous Uplift (CATE) | Pre-registered subgroup / meta-learner slices | `{{SUBGROUP_SLICES}}` | Out-of-fold cross-fitting (`K >= 5`); report Qini / AUUC with bootstrap confidence intervals |

### Provenance & Anti-Rot Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{EXPERIMENT_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

## Risks, Biases & Compensating Controls {#risks}

Record each entry as Failure Mode -> Detection Signal -> Mitigation / Rollback alongside accountable owner and blocker code.

| Risk / Unknown Ref | Impact & Failure Mode | Mitigation / Compensating Control | Owner | Blocker Code (if open) |
|---|---|---|---|---|
| `{{RISK_REF_SRM}}` | Bot filtering, client crash, or redirect latency drops one arm asymmetrically (`p < 0.001`), invalidating causal attribution | Enforce automated `igamc` Chi-Square SRM halt before computing treatment effects; inspect assignment-vs-exposure funnel | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |
| `{{RISK_REF_CUPED}}` | Including a post-assignment feature in `cuped_preperiod_covariates[]` biases ATE via collider/post-treatment leakage | Enforce immutable timestamp cutoff `t_feature < t_assign` in feature-pipeline query and CI schema check | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |
| `{{RISK_REF_SPILLOVER}}` | Shared marketplace supply or social network edges violate SUTVA, causing interference bias across arms | Switch from user-level randomization to geo-cluster or temporal switchback with washout `>= 2x` carryover | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & Audit Gate {#verification}

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Experiment & OR Rigor Gate | `python -B _shared/scripts/validators/check_experiment_or_rigor.py {{OUTPUT_SCHEMA_TARGET}} --strict` | {{EXIT_CODE_DOMAIN}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
