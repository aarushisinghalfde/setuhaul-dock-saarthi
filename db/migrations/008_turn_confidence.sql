-- Decision confidence per turn (agent/confidence.py): score 0-100, routing band and the evidence behind it.
CREATE TABLE IF NOT EXISTS turn_confidence (
    turn_id TEXT PRIMARY KEY,
    session_key TEXT NOT NULL,
    at TEXT NOT NULL,
    score INTEGER NOT NULL,
    band TEXT NOT NULL,          -- auto | inform | approve | human
    reasons TEXT NOT NULL        -- JSON [{why, minus}]
);
CREATE INDEX IF NOT EXISTS ix_turn_confidence_session ON turn_confidence (session_key, at);
