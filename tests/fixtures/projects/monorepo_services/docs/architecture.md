# Monorepo Architecture

The orders API SHALL authorize every charge through the external payment integration contract.
The shared models library SHALL keep backwards-compatible field types across minor releases.
Customer email addresses MUST be classified as personal data and purged within 30 days after account deletion.
Outbound HTTP calls to partner endpoints MUST enforce a 2-second timeout and circuit breaking at 50 percent failure.
