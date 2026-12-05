-- 5 Dec: a ticket the coordinator approved stays "in progress" until the shipment is delivered (or cancelled); the
-- sweep closes it then. One row per approved ticket, with the booking it made.
CREATE TABLE IF NOT EXISTS ticket_progress (
    ticket_id TEXT PRIMARY KEY,
    shipment_id TEXT,
    appointment_id TEXT,
    decided_by TEXT,
    decided_at TEXT NOT NULL,
    closed_at TEXT
);

-- What the agent did about each data alert: handled by a rule, re-planned with the driver, or sent to a human.
CREATE TABLE IF NOT EXISTS data_alert_actions (
    alert_id TEXT PRIMARY KEY,
    outcome TEXT NOT NULL,              -- GUARDED | AGENT_REPLAN | HUMAN | RESOLVED
    shipment_id TEXT,
    ticket_id TEXT,
    detail TEXT NOT NULL,
    at TEXT NOT NULL
);
