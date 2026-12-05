-- A ticket whose promised call-back / SLA time passed while it was still open is escalated once by the scheduler
-- sweep: the coordinators and the shift manager are alerted again and the driver is shown the desk number.
-- The ticket's priority is NOT changed (it mirrors the load's priority, which only planning may change).
CREATE TABLE IF NOT EXISTS ticket_overdue (
    ticket_id TEXT PRIMARY KEY,
    sla_due TEXT NOT NULL,
    escalated_at TEXT NOT NULL,
    escalated_to TEXT NOT NULL            -- who was alerted (e.g. coordinators+shift_manager)
);
