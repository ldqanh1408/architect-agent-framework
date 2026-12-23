# Form Guidance: typed_service

## Class
Page Class: `mechanism`

## Purpose
Typed service boundary interface, handlers and invariants.

## Required Fence Language
This form carries its executable contract in a fenced code block of type `text` in the contract section (`## 3. Executable Boilerplate`).

## Structural Contract
Authors must supply valid syntax in `text`. Ensure all types, identifiers, endpoints, and constraints conform to the system-wide architecture decisions and invariant rules.

## Example

```text
SERVICE: PaymentProcessingBoundary
OPERATIONS:
  authorize_payment(account_id: UUID, amount: Money) -> PaymentAuthToken
  capture_payment(auth_token: PaymentAuthToken) -> PaymentReceipt
  refund_payment(receipt_id: UUID, reason: str) -> RefundRecord
INVARIANTS:
  INV-PAY-1: Duplicate authorization requests with same idempotency key return identical token.
```
