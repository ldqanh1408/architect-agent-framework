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
# {{ROBOTICS_SAFETY_CASE_TITLE}} [{{STABLE_ID}}]

## Summary {#summary}

- **Read this when:** {{READ_THIS_WHEN_TRIGGER}}
- **Target Reader Persona:** {{TARGET_READER_PERSONA}}
- **Bottom-Line Scope & Verdict:** {{ROBOT_CLASS_OPERATING_ENVIRONMENT_AND_SAFETY_BOUNDARY}}
- **Non-Goals (Out of Scope Here):** {{EXPLICIT_NON_GOALS}}

This robotics functional safety case aligns with `ISO 10218:2025` (industrial and collaborative robot safety), `IEC 61508` (functional safety integrity levels `SIL-1` to `SIL-4`), `ISO 13849-1` (performance levels `PL-a` to `PL-e`), `ISO 12100` / `ISO 14971` hazard risk reduction, `OMG DDS / ROS 2` (`SROS2`) deterministic communication QoS, and `VDA 5050 v3.0.0` fleet emergency-stop governance. National machinery directives or regional occupational-safety statutes are never hardcoded here; jurisdictional rules bind solely via `jurisdictional-regulatory-research` (`jurisdiction-overlay-*.json`, TTL `<= 90` days).

## Context & Scope {#context}

| Attribute | Value | Provenance |
|---|---|---|
| Robot Class (`robot_class`) | `{{ROBOT_CLASS_CELL_COBOT_AMR_MANIP_HUMANOID}}` | {{PROVENANCE_CLASS}} |
| Primary Safety Standards | `ISO 10218:2025`, `IEC 61508`, `ISO 13849-1`, `VDA 5050 v3.0.0` | observed |
| Authoritative Schema | `_shared/schemas/robotics-iso10218-safety.schema.json` | observed |
| Safety PLC Supervisor | `safety_plc_supervisor: true`, `ai_planner_bypass_forbidden: true` | observed |
| Black-Box Log Retention | `>= 5` yr safety config & AI decisions; `>= 1` yr sensor logs | observed |
| Jurisdiction Overlay | {{JURISDICTION_OVERLAY_REF_OR_NONE}} | {{PROVENANCE_CLASS}} |
| As-Of Audit Date | `{{LAST_REVIEWED_YYYY_MM_DD}}` | observed |

## Safety Envelope, DDS QoS & AI Isolation Decisions {#decisions}

Keep distinct non-`SEAM`, non-`*-FIT` stable-ID prefixes `<= 2` per unsharded page (e.g., `SAFE-*` and `ADR-*`, or `AUDIT-*` and `ADR-*`).

Mandatory invariants enforced against `_shared/schemas/robotics-iso10218-safety.schema.json`:
1. Every operating cell or mobile workspace declares `>= 1` `ISO 10218:2025` zone (`restricted_space | operating_space | safeguarded_space | collaborative_workspace`) with explicit `operating_mode` (`manual-reduced-speed | automatic | collaborative-ssm | collaborative-pfl`) and `minimum_separation_mm >= 0`.
2. Every safety-rated function maps to `IEC 61508` `SIL-1..SIL-4`, `ISO 13849-1` `PL-a..PL-e`, and `diagnostic_coverage_pct` in `60..100`.
3. `safety_envelope_bounds` enforces hard physical limits (`max_speed >= 0.01`, `max_force >= 1 N`, `stop_distance >= 0.001`) supervised by an independent hardware/firmware Safety PLC (`safety_plc_supervisor: true`); probabilistic AI planners can NEVER bypass kinematic limits (`ai_planner_bypass_forbidden: true`).
4. `ROS 2 DDS QoS` isolates safety-critical command and E-stop topics (`RELIABLE`, `TRANSIENT_LOCAL`, bounded `DEADLINE` and `LIVELINESS` leases, `KEEP_LAST(N)`, `SROS2` mutual authentication/encryption) from high-bandwidth perception streams so camera/LiDAR bursts cannot starve heartbeat traffic.
5. `VDA 5050 v3.0.0` fleet orchestration defines deterministic `estop_action` (`stopCategory0 | stopCategory1 | startPause`) and `deadlock_recovery_policy` (`operator-confirmed-clear | deterministic-priority-yield | safe-zone-retreat`); black-box logging retains safety configuration and AI decisions for `>= 5` years and operational sensor logs for `>= 1` year under a `SHA-256` hash chain.

| Decision ID | Functional Safety / DDS / AI Rule | Safe-State Transition & Stop Category | Approver |
|---|---|---|---|
| `{{DECISION_ID}}` | {{SAFETY_DECISION_AND_NUMERIC_BOUND}} | {{SAFE_STATE_TRANSITION}} | {{APPROVER_ROLE}} |

### Alternatives Rejected & What Breaks If Violated

| Option | Why Rejected | What Breaks If Violated | Reversal Trigger |
|---|---|---|---|
| {{REJECTED_OPTION}} | {{REJECTION_RATIONALE}} | {{WHAT_BREAKS_IF_VIOLATED}} | {{REVERSAL_TRIGGER}} |

### Option 3 Progressive Spec Sharding & Placement Rules

| Artifact Shape | Max Lines / Tokens | Authority Role | Placement & Naming Constraint |
|---|---:|---|---|
| Single Unsharded Safety Case | `<= 350L` / `<= 2500` tok | `canonical` | Task SSOT slot only; `allowed_on_domain_seams: false` under `02-domains/.../{module}/` |
| Hub Document (`shards[]` > 0) | `100-180L` / `<= 2500` tok | `canonical` | Lists every companion shard in frontmatter `shards[]` and Hub Shard Navigation Table |
| Companion Shard (`parent_canonical`) | `100-300L` / `500-1500` tok | `shard` | Flat 1-level sibling `<shard_dir>/01-<slug>.md` (no leading `NN-` on `shard_dir`, H1-H3 max) |

## Safety Zones, Kinematic Envelope, ROS 2 DDS & Black-Box Interfaces {#interfaces}

Every structured artifact matching `*robotics-safety*.yaml` or `*robotics-safety*.json` maps 1:1 to `_shared/schemas/robotics-iso10218-safety.schema.json`.

### ISO 10218:2025 Zones & IEC 61508 Safety Functions

| Zone / Function ID | Zone Type & Mode | Min Separation (`mm`) | SIL / PL Target | Diagnostic Coverage (`%`) | Max Speed / Force / Stop Distance |
|---|---|---:|---|---:|---|
| `{{ZONE_OR_FUNC_ID}}` | `{{ZONE_TYPE}}` / `{{OPERATING_MODE}}` | {{MIN_SEPARATION_MM}} | `{{SIL_LEVEL}}` / `{{PL_LEVEL}}` | {{DIAG_COVERAGE_PCT}} | `{{MAX_SPEED}}` / `{{MAX_FORCE_N}} N` / `{{STOP_DISTANCE}}` |

### ROS 2 DDS QoS & VDA 5050 v3.0.0 Fleet E-Stop Contract

| Topic / Fleet Channel | Reliability & Durability | Deadline / Liveliness (`ms`) | History & SROS2 Auth | E-Stop Action & Deadlock Policy |
|---|---|---|---|---|
| `{{ROS2_TOPIC_OR_VDA_CHANNEL}}` | `{{RELIABILITY_DURABILITY}}` | `{{DEADLINE_MS}}` / `{{LIVELINESS_MS}}` | `KEEP_LAST({{DEPTH}})` / `SROS2` | `{{ESTOP_ACTION}}` / `{{DEADLOCK_POLICY}}` |

### AI Black-Box Flight Recorder & Retention Ledger

| Log Stream Class | Retention Floor (`yr`) | Signing / Hash Chain | Clock Sync Bound (`ms`) | Offboard Sync & Recovery |
|---|---:|---|---:|---|
| Safety Config & AI Decisions | `>= {{SAFETY_AI_RETENTION_YEARS}}` (`min 5`) | Append-only `SHA-256` chain | `<= {{PTP_SYNC_BOUND_MS}}` | {{OFFBOARD_ARCHIVE_TARGET}} |
| Operational Sensor Streams | `>= {{SENSOR_RETENTION_YEARS}}` (`min 1`) | Ring buffer + segment `SHA-256` | `<= {{PTP_SYNC_BOUND_MS}}` | {{INCIDENT_FREEZE_POLICY}} |

### Provenance & Anti-Rot Audit Ledger

SPYS-1.0 Frontmatter Contract: keep `generated: true`, `produced_by` as a single kebab-case slug (never a list), `source_digest` matching `^(?:sha256:)?[a-f0-9]{16,64}$`, `source_hashes: [{path, sha256}]`, `last_reviewed: "YYYY-MM-DD"`, `review_cycle_days: 1..365`, `authority_role` in `{canonical, delta-only, shard}`, and `diataxis_quadrant` in `{tutorial, how-to, reference, explanation}`.

| Claim | Classification | Source Path or ID | Digest / Date |
|---|---|---|---|
| {{SAFETY_CONTROLLED_CLAIM}} | provided / observed / derived / decided / assumed / unknown | {{SOURCE_PATH_OR_ID}} | `{{SOURCE_HASH_OR_DATE}}` |

## Risks, Residual Hazards & Open Unknowns {#risks}

Record each entry as Failure Mode -> Detection Signal -> Mitigation / Rollback alongside accountable owner and blocker code.

| Risk / Unknown Ref | Hazard Impact (`ISO 12100` / `ISO 14971`) | Safety PLC / Mechanical Mitigation | Owner | Blocker Code (if open) |
|---|---|---|---|---|
| `{{RISK_REF}}` | {{HAZARD_AND_SEVERITY_DETAIL}} | {{SAFETY_MITIGATION_CONTROL}} | {{RISK_OWNER}} | {{BLOCKER_CODE_OR_NONE}} |

## Verification & Audit Gate {#verification}

| Gate | Command (`argv`) | Exit | Evidence Timestamp (UTC) |
|---|---|---:|---|
| Output Docs Strict Gate | `python -B _shared/scripts/check_output_docs.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_DOCS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Anti-Rot v2 Gate | `python -B _shared/scripts/validators/check_docs_antirot_v2.py {{OUTPUT_TARGET}} --strict` | {{EXIT_CODE_ANTIROT}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
| Robotics Safety Envelope Validator | `python -B _shared/scripts/validators/check_robotics_safety_envelope.py {{ROBOTICS_ARTIFACT_TARGET}} --strict` | {{EXIT_CODE_ROBOTICS}} | `{{EVIDENCE_TIMESTAMP_UTC}}` |
