# Event Catalogue and Broker Policies

Every Kafka consumer for order, invoicing, and payments SHALL be idempotent because at-least-once delivery may redeliver messages.
Poison payments payloads MUST route to the dead-letter topic after three failed retries.
External payments gateway calls MUST respect provider rate limits of 100 requests per second.
Personal customer identifiers in payments broker logs SHALL expire under the 30-day retention schedule.
