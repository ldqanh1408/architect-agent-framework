---
generated: true
primary_layer: content
skill: {{SKILL_ID}}
source_hashes: []
---
# {{TITLE}} [{{STABLE_ID}}]

## Summary

{{THIS_PAGES_SCOPE_AND_WHAT_IT_RULES_OUT}}

## Detailed Description

> Data classification inventory, personal data (PII), retention schedules, and deletion policies.

## Data Classification Register

| Entity / Field | Classification | Sensitivity | Legal / Compliance Basis |
|---|---|---|---|
| {{FIELD}} | public / internal / confidential / restricted | low / medium / high / critical | GDPR Art. 6 / HIPAA / PCI-DSS |

## Personal Data and Privacy (PII)

| PII Attribute | Storage Location | Processing Purpose | Consent Mechanism |
|---|---|---|---|
| {{PII_FIELD}} | {{DATASTORE}} | {{PURPOSE}} | opt-in / contractual / legitimate interest |

## Retention Schedule and Deletion Lifecycle

| Classification Tier | Active Retention | Cold Archive | Purge / Deletion Method |
|---|---|---|---|
| transactional | 90 days | 1 year | Cryptographic erasure / Hard delete |
| compliance audit | 1 year | 7 years | Immutable cold archive, auto-purge |

## Cryptographic Controls and Masking

| Data State | Encryption Standard | Key Management | Masking / Anonymization |
|---|---|---|---|
| In Transit | TLS 1.3 | Automated cert renewal | N/A |
| At Rest | AES-256-GCM | KMS envelope encryption | Hash with salt / Partial redaction |

## Traceability

| Claim | Classification | Source | Freshness |
|---|---|---|---|
| {{CLAIM}} | observed / provided / derived / decided / assumed / unknown | {{PATH_OR_ID}} | {{HASH_OR_DATE}} |

## Verification

| Gate | Command | Exit | Evidence time |
|---|---|---:|---|
| {{GATE}} | {{ARGV}} | {{EXIT}} | {{TIME}} |

## Open Decisions

{{REQUEST_PAYLOADS_OR_NONE}}
