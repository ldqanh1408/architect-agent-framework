# Requirements

1. The system SHALL show only free slots for the chosen doctor.
2. The system SHALL reject a booking that overlaps an existing one for the same doctor.
3. The system SHALL let a patient cancel up to two hours before the start time.
4. The system MUST keep patient contact details private to the clinic staff.
5. The system SHALL send a reminder 24 hours before each appointment.

## Open questions

- Which channel carries reminders: email, SMS, or both?
- How long may the front desk hold a slot for a caller who has not confirmed?

## Use Cases

| ID | Actor | Use Case | Outcome |
| --- | --- | --- | --- |
| UC-01 | Patient | A patient SHALL book an appointment in a free doctor slot | Appointment reservation is confirmed |
| UC-02 | Patient | A patient MAY reschedule or cancel an existing appointment | Appointment slot is released |
| UC-03 | Front desk | Front desk staff SHALL view the shared appointment calendar | Double bookings are prevented |
| UC-04 | System | The system SHALL send an appointment reminder 24 hours before start | Patient receives timely reminder |
