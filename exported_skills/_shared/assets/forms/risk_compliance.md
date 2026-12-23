# Form Guidance: risk_compliance

## Class
Page Class: `mechanism`

## Purpose
Threat mitigations, risk register and compliance gate checks.

## Required Fence Language
This form carries its executable contract in a fenced code block of type `text` in the contract section (`## 3. Executable Boilerplate`).

## Structural Contract
Authors must supply valid syntax in `text`. Ensure all types, identifiers, endpoints, and constraints conform to the system-wide architecture decisions and invariant rules.

## Example

```text
RISK_REGISTER:
  RISK-01: Unauthorized data exfiltration
    MITIGATION: Encrypt at rest with KMS, mutual TLS, strict RBAC
    GATE: Verify automated compliance attestation before release.
  RISK-02: Denial of Service on public API
    MITIGATION: Rate limiting, WAF token bucket, circuit breakers
```
