# Domain Glossary

All service contracts SHALL use the canonical terms below consistently across APIs and events.

| Term | Definition | Owner |
|---|---|---|
| OrderRecord | Immutable purchase intent created by orders-api | orders-api |
| Settlement | Final ledger confirmation processed by billing-worker | billing-worker |
| CustomerRef | Pseudonymous identifier plus protected customer email reference | shared-models |
