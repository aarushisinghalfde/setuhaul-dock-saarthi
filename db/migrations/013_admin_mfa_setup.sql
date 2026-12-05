-- First admin sign-in sets up the authenticator in the browser: after the correct password a setup key is shown once,
-- and it is only kept (moved to admin_mfa) when the admin proves it with a valid code. Until then it waits here.
CREATE TABLE IF NOT EXISTS admin_mfa_pending (
    username TEXT PRIMARY KEY,
    secret TEXT NOT NULL,
    created_at TEXT NOT NULL
);
