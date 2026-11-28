-- Results of test and evaluation runs (pytest, golden set, model comparison, judge, dummy-data system check),
-- published from a laptop or the pipeline so the console Metrics page shows them with time and version.
CREATE TABLE IF NOT EXISTS eval_runs (
    run_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,            -- tests | e2e | golden_set | model_comparison | judge | live_check
    label TEXT NOT NULL,           -- e.g. "rules", "gemini_flash vs haiku_openrouter", "normal+stress"
    at TEXT NOT NULL,              -- ISO time the run finished (wall clock, not the scenario clock)
    version TEXT,                  -- git short SHA of the code that ran
    passed INTEGER,                -- headline pass count (when the run has one)
    total INTEGER,
    summary TEXT NOT NULL          -- JSON: the run's own summary (no PII: test data only)
);
CREATE INDEX IF NOT EXISTS ix_eval_runs_kind_at ON eval_runs (kind, at);
