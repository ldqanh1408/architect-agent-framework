# Form Guidance: aggregate_invariants

## Class
Page Class: `data_entity`

## Purpose
Domain aggregate root invariants and state transition rules.

## Required Fence Language
This form carries its executable contract in a fenced code block of type `text` in the contract section (`## 3. Executable Boilerplate`).

## Structural Contract
Authors must supply valid syntax in `text`. Ensure all types, identifiers, endpoints, and constraints conform to the system-wide architecture decisions and invariant rules.

## Example

```text
AGGREGATE: Order
ROOT_ENTITY: OrderId
INVARIANTS:
  INV-1: An order cannot be shipped unless status is Paid.
  INV-2: Total order amount equals sum of line items minus discounts.
  INV-3: Once status is Cancelled, no state transition is permitted.
TRANSITIONS:
  Draft -> Submitted -> Paid -> Shipped | Cancelled
```
