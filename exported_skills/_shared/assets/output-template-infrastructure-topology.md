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

> Environments, networks, module decomposition, and promotion lifecycle.

## 3. Executable Boilerplate

```terraform
{{IAC_MODULES_OR_CLUSTER_MANIFESTS}}
```

## Environments and Networks

| Environment | VPC / Network CIDR | Subnets | Ingress Policy |
|---|---|---|---|
| {{ENV_NAME}} | {{CIDR}} | {{SUBNETS}} | {{INGRESS}} |

## Module Architecture

| Module Name | Source / Provider | Responsibilities | Key Dependencies |
|---|---|---|---|
| {{MODULE_NAME}} | {{PROVIDER}} | {{RESPONSIBILITIES}} | {{DEPS}} |

## Promotion and Deployment Lifecycle

| Environment | Promotion Gate | Deployment Tool | Rollback SLA |
|---|---|---|---|
| dev -> staging | automated tests pass | CI pipeline | 5m |
| staging -> prod | approval gate | GitOps operator | 15m |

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
