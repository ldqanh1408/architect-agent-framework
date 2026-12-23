# Form Guidance: tradeoff_matrix

## Class
Page Class: `adr`

## Purpose
Option comparison and trade-off evaluation matrix.

## Required Fence Language
This form carries its executable contract in a fenced code block of type `markdown` in the contract section (`## 3. Executable Boilerplate`).

## Structural Contract
Authors must supply valid syntax in `markdown`. Ensure all types, identifiers, endpoints, and constraints conform to the system-wide architecture decisions and invariant rules.

## Example

```markdown
| Criterion | Weight | Option A | Option B | Option C |
|---|---|---|---|---|
| Latency | High | Good (10ms) | Poor (200ms) | Fair (50ms) |
| Operational Cost | Med | Moderate | High | Low |
| Maintainability | High | Excellent | Fair | Good |
| Total Score | | 8.5/10 | 5.0/10 | 7.5/10 |
```
