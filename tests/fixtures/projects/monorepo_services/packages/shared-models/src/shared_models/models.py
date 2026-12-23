"""Immutable value objects and PII-bearing customer references shared across services."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Money:
    currency: str
    cents: int


@dataclass(frozen=True)
class CustomerRef:
    customer_id: str
    email: str


@dataclass(frozen=True)
class OrderRecord:
    order_id: str
    customer: CustomerRef
    amount: Money
