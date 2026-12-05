-- Online evals: an LLM judge scores a sample of live driver turns against the reply-quality rubric
-- (evals/rubrics/reply_quality.md). Filled by the scheduler job "judge" (evals/online.py).
CREATE TABLE IF NOT EXISTS turn_judgements (
    turn_id TEXT PRIMARY KEY,
    session_key TEXT NOT NULL,
    turn_at TEXT NOT NULL,
    judged_at TEXT NOT NULL,
    judge_model TEXT,
    label TEXT NOT NULL,                 -- acceptable | not_acceptable | insufficient_evidence | error
    score REAL,                          -- weighted 1-10
    passed INTEGER NOT NULL DEFAULT 0,
    scores TEXT,                         -- JSON {accuracy, no_overpromise, clarity, language}
    notes TEXT
);
CREATE INDEX IF NOT EXISTS ix_turn_judgements_at ON turn_judgements (judged_at);
