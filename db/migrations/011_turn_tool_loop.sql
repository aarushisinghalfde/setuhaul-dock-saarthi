-- The read-only agentic loop (agent/agentic.py) per driver turn that used it: outcome (answered | guard_rejected |
-- round_cap | model_error), model rounds, and every tool call (name, validated args, ok, ms). Feeds the console
-- (tool calls per turn, per-tool usage, fallbacks) and the trace view.
CREATE TABLE IF NOT EXISTS turn_tool_loop (
    turn_id TEXT PRIMARY KEY,
    session_key TEXT NOT NULL,
    at TEXT NOT NULL,
    outcome TEXT NOT NULL,
    rounds INTEGER NOT NULL,
    tool_calls TEXT NOT NULL            -- JSON [{tool, args, ok, ms, error?}]
);
CREATE INDEX IF NOT EXISTS ix_turn_tool_loop_at ON turn_tool_loop (at);
