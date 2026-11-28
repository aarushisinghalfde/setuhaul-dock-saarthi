# DockSaarthi build report

> **As built (29 Nov 2026).** This document records the design as planned. Where the build differs, the current
> truth is in [ARCHITECTURE.md](ARCHITECTURE.md) and the deviations table in [PROGRESS.md](PROGRESS.md):
> - **Region and data:** AWS **ap-southeast-2 (Sydney)**, not ap-south-1; **Supabase Postgres**, not Neon; no Redis or
>   Upstash (history and state live in Postgres).
> - **Models:** **OpenRouter** Gemini 2.5 Flash (Claude Haiku backup); the Bedrock path stays in the code but was
>   blocked on the accounts used.
> - **Hosting:** the gateway Lambda serves the web app through API Gateway (CloudFront off); the agent runs on the
>   **AgentCore Runtime**, with an in-process fallback.


**As of:** Sat 28 Nov 2026, ~09:45 IST · **Deadline:** Sun 29 Nov 23:59 IST
**State:** built and evaluated locally, one squash commit per phase (tags `m0`–`m8`). **Nothing is deployed** (user rule:
build everything, stop before deploying resources). Every number below comes from a file in `results/`, produced by the
commands in §6 on the 4 Aug 2026 snapshot with the clock pinned at 10:15 IST.

## 1. What was built (by phase)
| Tag | Phase | What it contains |
|---|---|---|
| `m0` | Scaffold | Layout, settings, portable DB adapter (SQLite/Postgres), scenario clock, JSON logs, CI, docker-compose, dummy `.env.example` |
| `m1` | Capacity engine | Migration (holds, slot_claims, offers, approvals, tickets, FYI, data alerts, audit, accounts, trip codes); seed loader (D4 lane regrid, seed claims with overrun alerts, trip codes, hashed demo accounts, data audit); feasibility; offer/hold/confirm/release; lazy expiry + sweeper; tier-2 approvals (timeout → tier 3); atomic swap; tickets with hand-off; notification outbox; race test + negative control |
| `m2` | Allocator | FCFS baseline, greedy + transparent score + repair passes, CP-SAT option (guarded), replay, synthetic 6-facility / 32-dock network and 35-truck spike |
| `m4` | Agent | LangGraph nodes as pure functions + offline runner; rule parser (offline/fallback) + LLM structured understanding; code routing; 27 reply templates × 4 languages; PII recognizers; own language-ID model; ETA-slip model; scenario run |
| `m3` | Gateway | Booking-code + OTP / password login, lockout, active-trip gate; Cognito triggers; deny-by-default RBAC; service layer for every route; FastAPI app (RFC 7807, Idempotency-Key, rate limit) |
| `m6` | Web | Driver app + operations console (React + TS), demo mode replaying recorded engine output, Playwright E2E |
| `m8` | Infra | Terraform (ap-south-1) + dry-run deploy scripts + Lambda image; SSM secret loading |
| `m7` | Evals | 28-case golden set with code evaluators; v0 → v1 fixes; LLM-judge + RAGAS harness |

## 2. Evidence for the brief's deliverables
| Deliverable | Evidence | Result |
|---|---|---|
| 1. PDS + data audit | `capacity/alerts.py` (one SQL per defect), console **Data alerts**, `scripts/load_seed.py` | **38 alerts** (11 codes) covering all 10 defect classes: overweight 2, slot overruns 11 (3 of them run into a booked/blocked slot), stale confirmed 6, dock event not in slots 1, driver double trip 1, vehicle double trips 3, mislabelled ETA source 4, failed/queued notifications 2, dedupe key reused 1, live trips without a booking 4 |
| 2. Decision register (13) | `docs/02-decision-register.md` (evidence column now filled) | All 13 answered; evidence paths point to code, tests and results |
| 3. Prototype + README versions | Repo, `README.md` | Runs locally; versions listed; lock files to be generated on first install |
| 4. Scenario run (must-show 1–7, ends in escalation) | `results/scenario_run.json`, `results/scenario_transcript.md` (`python -m scenarios.run`) | See §3; ends with SHP1015 → tier-3 ticket with hand-off |
| 5. Integrity proof | `tests/test_race.py`, `results/race_*.json`, `scripts/evidence.py` | 10 and 50 simultaneous taps → **exactly 1 winner**; negative control (unique index dropped) → **10/10 "win" = double booking**; 7 integrity queries return 0 rows |
| 6. Client readout | to do (M9) | Needs the user's ROI figures |
| Optional scheduling tool | `capacity/allocate.py`, `results/replay.json` | See §4 |

## 3. The brief's 9 measures (scenario run, offline rules mode)
| # | Measure | Result |
|---|---|---|
| 1 | Time to usable outcome | p50 9.9 ms / p95 13.5 ms per turn **offline (no LLM)**; ≤ 3 turns per case. Live LLM latency not yet measured |
| 2 | Share resolved without takeover | **88%** (7 of 8 cases) |
| 3 | Conflicting allocations | **0** |
| 4 | Options later found infeasible | 2 of 31 shown (one lost to a faster driver, one hit by a breakdown after hold); both re-offered |
| 5 | No-slot escalations handled | 1 of 1 with a full hand-off record (SHP1015) |
| 6 | Driver waiting after rescheduling | avg 48.3 min, max 90 min (SHP1006, which lost the contested slot) |
| 7 | Slot utilisation (Jaipur, 11:00–16:00, open slots) | 47.8% |
| 8 | Priority-policy violations | **0** (definition: a lower-priority truck took a block offered to a higher-priority one while it had other options) |
| 9 | Clarification turns | max 1, median 0 |
| + | Detention risk (wait > 120 min) | 0 trucks |

## 4. Scheduling tool: replay (`results/replay.json`)
| Case | Policy | Served | High-priority unserved | CRITICAL wait | Priority-weighted wait | Avg wait |
|---|---|---|---|---|---|---|
| Seed contention (6 trucks, 10:15) | FCFS | 6/6 | 0 | 55 min | 370 | 21.7 min |
|  | **Greedy + repair** | 6/6 | 0 | **0 min** | **230 (−38%)** | 25.8 min |
| Synthetic spike (35 trucks, 4 facilities) | FCFS | 32/35 | 1 | 325 min | 7,962 | 170.9 min |
|  | **Greedy + repair** | **33/35** | **0** | **0 min** | **6,208 (−22%)** | 160.0 min |

CP-SAT fell back to greedy in the sandbox (OR-Tools not installed), so **no CP-SAT gain is shown yet**; per the brief (p.10) and
ADR-004 we keep greedy as the default and adopt CP-SAT only if a local replay shows a measurable gain.
Trade-off we will state in the readout: priority-first planning raises the average wait slightly on the seed case (+4.1 min)
because a NORMAL load waits longer while the CRITICAL load waits zero.

## 5. Conversation quality, models, UI
| Item | Result |
|---|---|
| Golden set (28 cases, en/hi/hi-Latn/pa, rules mode) | **v0 26/28 → v1 28/28** (`results/eval_report_v0.json`, `eval_report.json`). Fixes: a bare hour after "reaching" is read as a LOW-confidence ETA; text that looks like prompt injection is never content-routed. Checks: route 20/20, tier 7/7, escalation reason 6/6, language 6/6, dock rules 3/3, faithful reply 28/28, PII masked, text cannot book |
| Own language-ID model (char n-gram LR) | 95.3% on unseen phrasings (worst split 91.2%); English vs Hinglish 91.1% |
| ETA-slip model (LR, **synthetic** history) | AUC 0.726 vs 0.593 confidence-only; Brier 0.209 vs 0.240; only lowers planning confidence HIGH → MEDIUM at p ≥ 0.6 |
| PII | Indian recognizers (Aadhaar + Verhoeff, PAN, DL, vehicle reg, mobile, IFSC, email, known names) tested; times, order refs and shipment IDs not masked |
| Web | 8/8 Playwright specs in Chromium (demo mode); found and fixed a crash (Chrome's `scrollIntoView()` now returns a Promise) |

## 6. How to reproduce
```bash
pip install -r requirements-dev.txt && cp .env.example .env
python -m scripts.load_seed && pytest -q            # 126 tests
python -m scenarios.run && python -m evals.run && python -m scripts.evidence && python -m scripts.replay
cd web && npm install && npm run dev:mock           # UI demo mode
```

## 7. Not verified yet (written, needs the first real run on the user's machine or AWS)
FastAPI/Mangum layer · LangGraph StateGraph wiring · live LLM calls (OpenRouter Gemini, Bedrock Haiku) and their latency/cost ·
Presidio + spaCy pass · CP-SAT · Postgres path (docker-compose) · Cognito triggers and JWKS · **SPA Cognito sign-in (only local
login is wired in the UI)** · AgentCore wrapper and CLI flags · Terraform validate/plan · `tsc` + `vite build` ·
model comparison (Gemini vs Haiku) · LLM judge + RAGAS · Locust spike on the API.

## 8. Deviations from the plan (need the user's OK)
See `docs/PROGRESS.md` → "As-built deviations": holds/claims in new tables (brief tables untouched); D4 30-min buffer then
90-min slots from 12:30; part-way slot starts; overflow-only changeover; greedy + repair; commitment windows (120/180 min);
contradictory data → tier 3 with options; plain CSS instead of Tailwind/shadcn; refined priority-violation definition.

## 9. Next steps
1. User pushes the bundle (fast-forward on top of the initial commit). 2. Local run of the unverified layers; fix findings.
3. Live LLM evals + model comparison. 4. SPA Cognito sign-in. 5. On approval: bootstrap → plan → review → apply → secrets →
agent → web. 6. Readout + deck (ROI from the user's figures) by the Sun 14:00 freeze.
