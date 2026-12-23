# Clinic Booking Diagrams

## C4 Container View

```mermaid
C4Container
  Person(patient, "Patient", "Books clinic appointments")
  Container(booking_web, "Booking Portal", "TypeScript", "Patient self-service UI")
  Container(booking_api, "Appointment API", "Python", "Slot lookup and reservation service")
  ContainerDb(booking_db, "Clinic DB", "PostgreSQL", "Appointments and doctor slots")
  Rel(patient, booking_web, "Books slot", "HTTPS")
  Rel(booking_web, booking_api, "Submits booking", "JSON")
  Rel(booking_api, booking_db, "Persists appointment", "SQL")
```

## Booking Sequence

```plantuml
@startuml
actor Patient
actor FrontDesk
participant BookingAPI
Patient -> BookingAPI : book appointment
BookingAPI --> Patient : booking confirmed
@enduml
```
