-- One-time location snapshots shared by a driver in the chat, and the route ETA computed from each.
-- Kept apart from eta_updates (the brief's table and its source_type list stay untouched): the driver-declared ETA
-- and the route ETA are both kept; latest_eta() decides which one scheduling uses and records why.
CREATE TABLE IF NOT EXISTS location_snapshots (
    snapshot_id TEXT PRIMARY KEY,
    shipment_id TEXT NOT NULL REFERENCES shipments(shipment_id),
    driver_id TEXT NOT NULL,
    status TEXT NOT NULL,            -- OK | DENIED | UNAVAILABLE | STALE | INACCURATE | ROUTE_FAILED
    lat REAL, lon REAL, accuracy_m REAL,
    captured_at TEXT,                -- browser time of the fix (wall clock)
    received_at TEXT NOT NULL,       -- wall clock when it reached us
    scenario_at TEXT NOT NULL,       -- system (scenario) time, the base of route_eta
    provider TEXT,                   -- geoapify | estimate
    distance_km REAL, duration_min REAL,
    route_eta TEXT,                  -- scenario_at + travel time - age of the fix
    valid_until TEXT,                -- scenario time after which the route ETA is no longer used
    error TEXT
);
CREATE INDEX IF NOT EXISTS ix_location_snapshots_shipment ON location_snapshots (shipment_id, received_at);
