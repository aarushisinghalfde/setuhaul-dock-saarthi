-- One row per driver turn: what the agent did, how long each step took, which model answered, tokens and cost.
-- Feeds the console (conversation trail + step waterfall) and the live metrics. Text here is PII-masked only.
CREATE TABLE IF NOT EXISTS agent_turns (
    turn_id TEXT PRIMARY KEY,
    session_key TEXT NOT NULL,
    driver_id TEXT NOT NULL,
    shipment_id TEXT NOT NULL,
    facility_id TEXT,
    request_id TEXT,
    at TEXT NOT NULL,                 -- scenario clock
    turn_ms REAL,
    branch TEXT,
    tier INTEGER NOT NULL DEFAULT 0,
    reply_key TEXT,
    intent TEXT,
    understood TEXT,                  -- JSON of the structured understanding
    understand_source TEXT,           -- llm | rules
    reply_source TEXT,                -- template | llm-reworded
    offer_count INTEGER NOT NULL DEFAULT 0,
    ticket_id TEXT,
    lang TEXT,
    lang_method TEXT,
    pii_found TEXT,                   -- JSON list of entity types (never values)
    signals TEXT,                     -- JSON list (safety, penalty, ...)
    injection INTEGER NOT NULL DEFAULT 0,
    steps TEXT NOT NULL,              -- JSON [{node, ms}]
    llm_calls TEXT,                   -- JSON [{role, model, ms, ok, input_tokens, output_tokens, error}]
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    cost_usd REAL NOT NULL DEFAULT 0,
    langsmith_run_id TEXT,
    text_masked TEXT,
    reply_text TEXT
);
CREATE INDEX IF NOT EXISTS ix_agent_turns_session ON agent_turns (session_key, at);
CREATE INDEX IF NOT EXISTS ix_agent_turns_at ON agent_turns (at);
