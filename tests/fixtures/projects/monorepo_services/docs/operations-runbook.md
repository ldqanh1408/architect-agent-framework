# Operations Runbook

Operators SHALL deploy orders-api before billing-worker during schema upgrades and verify readiness probes.
On sustained 5xx error bursts above two percent, the on-call engineer MUST roll back the compose deployment within 10 minutes.
