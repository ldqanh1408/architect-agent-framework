---
title: Polyglot Orders Reference System
context: orders
---

# Polyglot Orders Reference System

The `orders` bounded context manages order capture, persistence, event publication, and operator views.

## Architecture Overview

Every order request must authenticate via bearer OAuth2 before mutating the `orders` datastore table.
Order creation emits an `orders.created` event for downstream fulfillment consumers.

~~~mermaid
flowchart LR
  UI[Frontend] --> API[Orders API]
  API --> DB[(Orders DB)]
~~~

~~~plantuml
@startuml
actor Customer
participant OrdersAPI
database OrdersDB
Customer -> OrdersAPI : POST /api/orders
OrdersAPI -> OrdersDB : INSERT orders
@enduml
~~~
