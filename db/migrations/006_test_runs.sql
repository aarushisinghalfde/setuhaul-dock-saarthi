-- Test runs uploaded from the console (CSV): each row is one driver case pushed through the real pipeline.
CREATE TABLE IF NOT EXISTS test_runs (
    run_id TEXT PRIMARY KEY,
    created_by TEXT NOT NULL,
    at TEXT NOT NULL,
    file_name TEXT NOT NULL,
    status TEXT NOT NULL,                 -- QUEUED | RUNNING | DONE | FAILED
    rows_total INTEGER NOT NULL,
    rows_done INTEGER NOT NULL DEFAULT 0,
    summary TEXT
);
CREATE TABLE IF NOT EXISTS test_run_rows (
    run_id TEXT NOT NULL REFERENCES test_runs(run_id),
    row_no INTEGER NOT NULL,
    input TEXT NOT NULL,                  -- JSON of the CSV row
    shipment_id TEXT,
    outcome TEXT,                         -- booked_tier0/1 | awaiting_approval | ticket | <branch> | error:...
    expected TEXT,
    passed INTEGER,
    detail TEXT,
    ms REAL,
    PRIMARY KEY (run_id, row_no)
);
