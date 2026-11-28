-- DockSaarthi additions to the supplied SetuHaul schema. The brief's 18 tables are kept as they are
-- (minimal schema change); everything new lives in these tables. Portable SQL: runs on SQLite and Postgres.
-- IDs are TEXT; times are ISO-8601 IST text like the seed; booleans are INTEGER 0/1.

CREATE TABLE IF NOT EXISTS scenario_clock (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    mode TEXT NOT NULL DEFAULT 'pinned',
    pinned_at TEXT NOT NULL,
    offset_s INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS facility_config (
    facility_id TEXT PRIMARY KEY REFERENCES facilities(facility_id),
    changeover_min INTEGER NOT NULL DEFAULT 10,
    gate_to_dock_min INTEGER NOT NULL DEFAULT 10,
    driver_hold_s INTEGER NOT NULL DEFAULT 180,
    system_hold_s INTEGER NOT NULL DEFAULT 600,
    contention_window_s INTEGER NOT NULL DEFAULT 60,
    lane_dock_id TEXT,
    lane_slot_min INTEGER NOT NULL DEFAULT 90,
    last_new_start TEXT NOT NULL DEFAULT '21:00',
    owned_by_setuhaul INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS trip_codes (
    code TEXT PRIMARY KEY,
    shipment_id TEXT NOT NULL UNIQUE REFERENCES shipments(shipment_id),
    order_reference TEXT NOT NULL,
    driver_id TEXT NOT NULL REFERENCES drivers(driver_id),
    issued_at TEXT NOT NULL,
    revoked_at TEXT
);

CREATE TABLE IF NOT EXISTS driver_accounts (
    driver_id TEXT PRIMARY KEY REFERENCES drivers(driver_id),
    cognito_sub TEXT UNIQUE,
    phone TEXT NOT NULL,
    preferred_lang TEXT NOT NULL DEFAULT 'en' CHECK (preferred_lang IN ('en','hi','hi-Latn','pa')),
    password_hash TEXT,
    failed_attempts INTEGER NOT NULL DEFAULT 0,
    locked_until TEXT,
    active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS staff_accounts (
    username TEXT PRIMARY KEY,
    cognito_sub TEXT UNIQUE,
    contact_id TEXT,
    display_name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('coordinator','shift_manager','admin')),
    facility_ids TEXT NOT NULL,          -- JSON array; ["*"] = all
    phone TEXT,
    password_hash TEXT,
    active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS offers (
    offer_id TEXT PRIMARY KEY,
    session_key TEXT NOT NULL,
    shipment_id TEXT NOT NULL REFERENCES shipments(shipment_id),
    dock_id TEXT NOT NULL REFERENCES docks(dock_id),
    slot_ids TEXT NOT NULL,              -- JSON array of consecutive slot ids
    start_ts TEXT NOT NULL,
    end_ts TEXT NOT NULL,
    rank INTEGER NOT NULL,
    tier INTEGER NOT NULL,
    needs_approval INTEGER NOT NULL DEFAULT 0,
    approval_kind TEXT,
    lane INTEGER NOT NULL DEFAULT 0,
    reason TEXT NOT NULL,
    batch_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    superseded INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS holds (
    hold_id TEXT PRIMARY KEY,
    offer_id TEXT REFERENCES offers(offer_id),
    shipment_id TEXT NOT NULL REFERENCES shipments(shipment_id),
    dock_id TEXT NOT NULL,
    slot_ids TEXT NOT NULL,
    start_ts TEXT NOT NULL,
    end_ts TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('DRIVER','SYSTEM','STAFF')),
    status TEXT NOT NULL CHECK (status IN ('HELD','PENDING_APPROVAL','CONFIRMED','EXPIRED','RELEASED','REJECTED')),
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    appointment_id TEXT,
    created_by TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_one_live_hold_per_shipment
    ON holds (shipment_id) WHERE status IN ('HELD','PENDING_APPROVAL');

-- THE integrity guarantee: one active claim per slot, whoever holds it (a hold or an appointment).
CREATE TABLE IF NOT EXISTS slot_claims (
    claim_id TEXT PRIMARY KEY,
    slot_id TEXT NOT NULL REFERENCES appointment_slots(slot_id),
    holder_kind TEXT NOT NULL CHECK (holder_kind IN ('HOLD','APPOINTMENT')),
    holder_id TEXT NOT NULL,
    shipment_id TEXT NOT NULL,
    claim_kind TEXT NOT NULL CHECK (claim_kind IN ('SINGLE','CONSECUTIVE')),
    block_start TEXT NOT NULL,           -- when this holder's unload starts (after any spill)
    tail_end TEXT NOT NULL,              -- unload end + changeover: the next slot cannot start before this
    is_legacy INTEGER NOT NULL DEFAULT 0,
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_one_active_claim_per_slot ON slot_claims (slot_id) WHERE active = 1;
CREATE INDEX IF NOT EXISTS ix_claims_holder ON slot_claims (holder_kind, holder_id);

CREATE TABLE IF NOT EXISTS approvals (
    approval_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('SWAP','BUMP','AFTER_HOURS','CUSTOMER_COMMITMENT','THIRD_PARTY','MOVES_OTHER')),
    facility_id TEXT NOT NULL,
    shipment_id TEXT NOT NULL,
    hold_id TEXT,
    payload TEXT NOT NULL,               -- JSON: before/after, summary
    status TEXT NOT NULL CHECK (status IN ('PENDING','APPROVED','REJECTED','EXPIRED')),
    requested_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    decided_by TEXT,
    decided_at TEXT,
    reason TEXT,
    min_role TEXT NOT NULL DEFAULT 'coordinator'
);

CREATE TABLE IF NOT EXISTS escalation_tickets (
    ticket_id TEXT PRIMARY KEY,
    tier INTEGER NOT NULL DEFAULT 3,
    reason_code TEXT NOT NULL,
    facility_id TEXT,
    shipment_id TEXT,
    driver_id TEXT,
    priority TEXT NOT NULL DEFAULT 'NORMAL',
    status TEXT NOT NULL CHECK (status IN ('OPEN','TAKEN','RESOLVED','CLOSED','CALLBACK')),
    owner TEXT,
    handoff TEXT NOT NULL,               -- JSON hand-off record
    created_at TEXT NOT NULL,
    sla_due TEXT NOT NULL,
    resolved_at TEXT
);

CREATE TABLE IF NOT EXISTS fyi_flags (
    flag_id TEXT PRIMARY KEY,
    facility_id TEXT NOT NULL,
    shipment_id TEXT NOT NULL,
    reason TEXT NOT NULL,
    detail TEXT NOT NULL,
    created_at TEXT NOT NULL,
    acknowledged_by TEXT
);

CREATE TABLE IF NOT EXISTS data_alerts (
    alert_id TEXT PRIMARY KEY,
    code TEXT NOT NULL,
    severity TEXT NOT NULL CHECK (severity IN ('LOW','MEDIUM','HIGH')),
    facility_id TEXT,
    entities TEXT NOT NULL,              -- JSON array of row ids
    detail TEXT NOT NULL,
    action TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'OPEN',
    detected_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_alert_code_entities ON data_alerts (code, entities);

CREATE TABLE IF NOT EXISTS audit_log (
    audit_id TEXT PRIMARY KEY,
    at TEXT NOT NULL,
    actor TEXT NOT NULL,
    actor_role TEXT NOT NULL,
    action TEXT NOT NULL,
    entity TEXT NOT NULL,
    before_json TEXT,
    after_json TEXT,
    reason TEXT,
    request_id TEXT
);

CREATE TABLE IF NOT EXISTS idempotency (
    key TEXT PRIMARY KEY,
    scope TEXT NOT NULL,
    response TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS processed_messages (
    fingerprint TEXT PRIMARY KEY,
    external_id TEXT,
    reply_ref TEXT,
    seen_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS conversations (
    session_key TEXT PRIMARY KEY,
    driver_id TEXT NOT NULL,
    shipment_id TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'AGENT' CHECK (mode IN ('AGENT','HUMAN')),
    owner_staff TEXT,
    lang TEXT NOT NULL DEFAULT 'en',
    stage TEXT NOT NULL DEFAULT 'NEW',
    clarify_count INTEGER NOT NULL DEFAULT 0,
    state_json TEXT NOT NULL DEFAULT '{}',
    version INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS conversation_messages (
    message_id TEXT PRIMARY KEY,
    session_key TEXT NOT NULL,
    sender TEXT NOT NULL CHECK (sender IN ('driver','agent','staff','system')),
    text_masked TEXT NOT NULL,           -- PII-masked text (what logs/LLM/analytics see)
    text_raw TEXT,                       -- original; access-controlled; 30-day retention
    text_en TEXT,                        -- translation for staff
    lang TEXT NOT NULL,
    payload TEXT,                        -- JSON (offers etc.)
    at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_conv_msgs ON conversation_messages (session_key, at);

CREATE TABLE IF NOT EXISTS driver_events (
    event_id TEXT PRIMARY KEY,
    session_key TEXT NOT NULL,
    seq INTEGER NOT NULL,
    kind TEXT NOT NULL,
    payload TEXT NOT NULL,
    at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_driver_events ON driver_events (session_key, seq);

CREATE TABLE IF NOT EXISTS notifications (
    notification_id TEXT PRIMARY KEY,
    shipment_id TEXT NOT NULL,
    audience TEXT NOT NULL CHECK (audience IN ('CARRIER','CONSIGNEE','WAREHOUSE','OPS','DRIVER')),
    channel TEXT NOT NULL CHECK (channel IN ('EMAIL','SMS','INTERNAL')),
    recipient TEXT,
    subject TEXT NOT NULL,
    body TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('QUEUED','SENT','DELIVERED','FAILED')),
    created_at TEXT NOT NULL,
    retry_count INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS settings_flags (
    name TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
