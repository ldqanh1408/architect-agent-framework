# Event catalogue

- order.placed: published by the order service when a customer checks out.
- invoice.created: published by the invoicer for each placed order.
- payment.settled: published by the payments service when funds arrive.

Every consumer SHALL be idempotent because events may be delivered more than once.
