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

> Command syntax, flags, positional arguments, exit codes, and config precedence.

## Command Syntax and Flags

`
{{COMMAND_NAME}} [OPTIONS] [ARGUMENTS...]
`

| Flag / Option | Type | Default | Description |
|---|---|---|---|
| {{FLAG}} | {{TYPE}} | {{DEFAULT}} | {{DESCRIPTION}} |

## Exit Codes and Errors

| Exit Code | Reason | Error Message Pattern | Recovery |
|---|---|---|---|
| {{EXIT_CODE}} | {{REASON}} | {{PATTERN}} | {{RECOVERY}} |

## Configuration Precedence

1. Command-line flags and arguments
2. Environment variables
3. Workspace configuration (.aaf/config.json)
4. Global user configuration (~/.aaf/config.json)
5. Built-in defaults

## Environment Variables

| Variable | Type | Description | Default |
|---|---|---|---|
| {{ENV_VAR}} | {{TYPE}} | {{DESCRIPTION}} | {{DEFAULT}} |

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
