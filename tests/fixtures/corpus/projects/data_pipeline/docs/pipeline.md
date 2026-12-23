# Pipeline design

The pipeline SHALL run every night at 02:00 and SHALL finish before 05:00.
The load step MUST be idempotent: re-running a day replaces that day's rows.
The warehouse SHALL expose a daily revenue view for the finance team.
