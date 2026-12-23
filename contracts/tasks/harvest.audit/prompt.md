# Task Contract Prompt: `harvest.audit` (`v1.0.0`)

## Purpose
Execute independent sampling and forensic verification of claims in `.aaf/canonical-architecture-ledger.json` against raw source units without peeking at intermediate harvester state.

## Mandatory Verification Rules
- Execute in an isolated session independent of Harvester and Leader.
- Audit verbatim character spans and citation accuracy.
- Calculate precision and recall against sampled units.
- For prose-only specification/SRS workspaces where deterministic code/schema parsers emitted no structural evidence tokens, record each architectural evidence kind supported by the specification in `verified_evidence` (`kind`, `source_path`, verbatim `quote`, optional `context_slug`). The runtime verifies every kind against the active skill-derived evidence vocabulary and every quote byte-for-byte against disk.
- Emit `HarvestAuditReport/v1` with explicit discrepancy list.
