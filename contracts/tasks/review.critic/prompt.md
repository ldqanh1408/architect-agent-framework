# Task Contract Prompt: `review.critic` (`v1.0.0`)

## Purpose
Execute fail-closed deterministic verification chain (`PageVerificationChain`) across authored specification pages.

## Mandatory Verification Rules
- Never rewrite or modify page content during verification.
- Report exact path, line, severity (`blocker`, `major`, `minor`), and error code for each finding.
- Verify verbatim quote anchoring against harvested source snapshot.
- Enforce that a page passes only when findings are empty and status is PASS.
