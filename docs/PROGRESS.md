# Progress Tracker

**Updated:** 28 Nov 2026 ~09:50 IST · **Deadline:** Sun 29 Nov 23:59 IST

| Field | Status |
|---|---|
| **Current phase** | Build complete locally (M0–M8-prep). **Stopped before any cloud deploy** (user rule). |
| **Built (phase tags)** | `m0` scaffold · `m1` capacity engine + race proof · `m2` allocator + replay · `m3` gateway · `m4` agent, models, scenario run · `m6` web · `m7` evals · `m8` infra (not applied) |
| **Verified here** | 126 pytest tests (race 1/10 and 1/50, negative control double-books); scenario run: 0 conflicts, 0 priority violations, 88% without takeover, ends in SHP1015 escalation; golden set 28/28 (v0 26/28); language ID 95.3% held-out; ETA-slip AUC 0.726 vs 0.593; web 8/8 Playwright in Chromium (demo mode) |
| **Written, not verified here** | FastAPI/Mangum layer, LangGraph wiring, live LLM calls, Presidio, CP-SAT, Postgres path, Cognito triggers, AgentCore wrapper, Terraform (no binaries/network in the build sandbox) |
| **Blockers** | (1) Run `pip install` + `pytest` + `docker compose up` on your machine (first real run of the unverified layers); (2) AWS ap-south-1 account + Bedrock Haiku access, Neon, Upstash, LangSmith, OpenRouter keys; (3) ROI figures for the readout |
| **Decisions required from you** | Approve deploying (plan → review → `apply.sh`); confirm the as-built deviations below |
| **Report** | `docs/BUILD-REPORT.md`: what was built, the evidence for each deliverable, the 9 measures, what is unverified |
| **Git** | Your initial commit `8f02828` (pushed 28 Nov 09:17) is the root; all phase commits sit on top of it, so pushing is a fast-forward. Bundle: `fde python/docksaarthi-v3.bundle` |
| **Next action** | Push the phase bundle; run the local stack; fix anything the first real FastAPI/LangGraph run shows; then plan → apply on approval; readout deck |

## As-built deviations from the plan (need your OK)
| Plan | As built | Why |
|---|---|---|
| ALTER `appointments` (HELD/EXPIRED statuses, hold columns) | Brief's 18 tables untouched; new `holds` + `slot_claims` tables; bookings use existing statuses | Minimal schema change; the seed's own unique index keeps working; holds never pollute appointments |
| D4 regrid: 90-min slots from 12:00 | 30-min buffer slot 12:00–12:30, then 90-min slots 12:30–21:30 | The seed's SHP1009 (75 min on D4 at 11:00) overruns to 12:25; the buffer absorbs it without wasting a lane slot |
| Slot start ≥ planning ETA | A free slot can be entered part-way (start = max(slot start, ETA + buffer, previous truck's tail)) | Your "minimum to no waiting" rule; shown as "starts as soon as you reach the dock" |
| Changeover 10 min | Overflow-only: the unload may run ≤ 10 min past the block if the next slot is free (flagged *tight*) | Matches the measured 8–13 min turnover without blocking whole slots |
| Greedy baseline | Greedy + up to 3 transparent repair passes (move an unserved truck first, keep only strictly better plans) | Plain priority greedy left SHP1012 (must leave by 13:30) unserved; FCFS served it |
| Customer commitment (tier 2) | Window = original slot start + 120 min (CRITICAL) / 180 min (HIGH), in `config/scoring.yaml` | The brief names commitments but gives no number |
| Contradictory data | DRV007 on two trucks → tier 3 with the engine's options in the hand-off (assisted booking) | Brief p.9 reserves contradictory data for a person |
| UI: Tailwind + shadcn | Plain CSS variables + small TSX kit | Fewer dependencies, lower build risk |
| Priority-policy measure | Violation = a lower-priority truck took a block offered to a higher-priority one *while it had other options* | A naive "earlier start" check flagged a truck whose only feasible slot it was |
