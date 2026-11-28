-- Local-mode auth challenges (Cognito CUSTOM_AUTH holds these in the cloud). OTPs are stored hashed.
CREATE TABLE IF NOT EXISTS auth_challenges (
    session TEXT PRIMARY KEY,
    subject_kind TEXT NOT NULL CHECK (subject_kind IN ('DRIVER','STAFF')),
    subject_id TEXT NOT NULL,
    shipment_id TEXT,
    otp_hash TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    used INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS staff_lockouts (
    username TEXT PRIMARY KEY,
    failed_attempts INTEGER NOT NULL DEFAULT 0,
    locked_until TEXT
);
