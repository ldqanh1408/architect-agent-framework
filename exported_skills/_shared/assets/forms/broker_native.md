# Form Guidance: broker_native

## Class
Page Class: `event_message`

## Purpose
Native message broker payload schema and routing keys.

## Required Fence Language
This form carries its executable contract in a fenced code block of type `yaml` in the contract section (`## 3. Executable Boilerplate`).

## Structural Contract
Authors must supply valid syntax in `yaml`. Ensure all types, identifiers, endpoints, and constraints conform to the system-wide architecture decisions and invariant rules.

## Example

```yaml
topic: order-events-v1
routing_key: order.status.changed
partition_key: order_id
serialization: avro
schema:
  type: record
  name: OrderEvent
  fields:
    - name: order_id
      type: string
    - name: status
      type: string
```
