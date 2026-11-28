-- Cloud sign-in hand-off: after the gateway has checked the driver (ID + booking code + OTP/password) or the staff
-- member, it signs them into Cognito with a single-use nonce. The Cognito triggers accept only an unused, unexpired
-- nonce for that username and put these claims into the token. Only hashes are stored; real time (epoch seconds).
CREATE TABLE IF NOT EXISTS cognito_handoffs (
    nonce_hash TEXT PRIMARY KEY,
    username TEXT NOT NULL,
    claims TEXT NOT NULL,
    created_epoch INTEGER NOT NULL,
    expires_epoch INTEGER NOT NULL,
    used_epoch INTEGER
);
CREATE INDEX IF NOT EXISTS ix_cognito_handoffs_user ON cognito_handoffs (username, used_epoch);
