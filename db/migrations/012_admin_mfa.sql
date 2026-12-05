-- Admin second factor (authenticator app, RFC 6238). The admin signs in at /admin with password + a 6-digit code;
-- a stolen password alone is not enough. last_step stops a code from being used twice.
CREATE TABLE IF NOT EXISTS admin_mfa (
    username TEXT PRIMARY KEY,
    secret TEXT NOT NULL,
    created_at TEXT NOT NULL,
    last_step INTEGER NOT NULL DEFAULT 0
);
