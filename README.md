# DockSaarthi: SetuHaul driver-exception and dock-rescheduling service

FDE Academy Mini Project 2 (SetuHaul Logistics). A driver who is running late chats with DockSaarthi in English,
Hindi, Hinglish or Punjabi and gets a dock slot that is never promised to two trucks. The LLM only understands
and words replies; a deterministic engine decides feasibility, holds and bookings; people handle what the brief
reserves for people (safety, penalties, no-slot cases, contradictory data).

> **Status (28 Nov 2026):** built and evaluated locally. **No cloud resource has been deployed.**
> Phases land as one squash commit each, tagged `m0`, `m1`, `m2`, `m3`, `m4`, `m6`, `m8`.

## Run it locally
```bash
python -m venv .venv && . .venv/bin/activate          # Python 3.12 (also tested on 3.13)
pip install -r requirements-dev.txt
cp .env.example .env                                   # dummy values; set LOCAL_JWT_SECRET (>= 32 bytes)
python -m scripts.load_seed                            # SQLite at var/docksaarthi.db (snapshot + migrations + audit)
pytest -q                                              # 126 tests incl. 10/50-way race + negative control
python -m scenarios.run                                # must-show 1-7 -> results/scenario_run.json + transcript
python -m evals.run                                    # 28-case golden set (4 languages) -> results/eval_report.json
python -m scripts.evidence                             # integrity queries (must be empty)
python -m scripts.replay                               # FCFS vs greedy vs CP-SAT -> results/replay.json
uvicorn gateway.main:app --reload                      # API on :8000 (docs at /api/docs)
cd web && npm install && npm run dev                   # UI on :5173 (driver /driver, staff /console)
cd web && npm run dev:mock                             # UI demo mode, no backend
docker compose up -d --build --wait                    # Postgres + Redis + gateway + scheduler + web
```
Demo logins are dummy local values: driver `DRV006` + its booking code (`trip_codes` table; the OTP is shown in
local mode), staff `neha` / `anita` / `admin` with `LOCAL_STAFF_PASSWORD` (default `change-me-staff`).

## What is where
| Path | What |
|---|---|
| `capacity/` | Engine: feasibility, ranking, holds/claims/confirm/swap, tiers, data audit, allocator (greedy + repair, CP-SAT) |
| `agent/` | LangGraph nodes (pure functions + offline runner), rule parser + LLM understand, i18n templates, PII, language ID |
| `gateway/` | Auth (booking code + OTP, Cognito triggers), deny-by-default RBAC, service layer, FastAPI app, Lambda entry |
| `models/` | Our own models: language ID (char n-gram LR), ETA-slip risk (LR) |
| `scenarios/`, `evals/`, `scripts/` | Scenario run, golden-set evals, seed loader, evidence, replay, mock-fixture export |
| `web/` | React driver app + operations console (demo mode + Playwright E2E) |
| `infra/` | Terraform (ap-south-1) + dry-run deploy scripts. **Not applied.** |
| `docs/` | Discovery, decisions, HLD/LLD, ADRs, LOOPs, reviews, PRD, plans |

## Verification status (honest)
| Part | Status |
|---|---|
| Capacity engine, race proof, allocator, data audit, seed loader (SQLite) | **Verified**: pytest |
| Agent offline (rules mode), i18n, PII recognizers, language ID, ETA-slip model, scenario run, golden set 28/28 | **Verified**: pytest + reports in `results/` |
| Gateway service layer, auth, RBAC route coverage | **Verified**: pytest |
| Web UI (demo mode) | **Verified**: esbuild bundle + 8/8 Playwright specs in Chromium. `tsc`/`vite build` not run here |
| FastAPI/Mangum layer, LangGraph wiring, LLM calls (OpenRouter/Bedrock), Presidio, CP-SAT, Postgres path, Cognito triggers, AgentCore wrapper | **Written, unverified here** (packages/network unavailable in the build sandbox). Run `pytest` + `docker compose up` locally first |
| Terraform + deploy scripts | **Written, not validated or applied** (no terraform binary here). CI runs `terraform validate` |

## Library versions
Tested in the build sandbox (28 Nov 2026): Python 3.13 · numpy 2.5.3 · scikit-learn 1.9.1 · pydantic 2.13.5 ·
PyJWT 2.15.0 · PyYAML 6.0.3 · pytest 9.1.1 · React 19.2 · Playwright 1.63 · esbuild 0.28.
`requirements.txt` holds lower bounds for the rest (FastAPI, LangChain, LangGraph, OR-Tools, Presidio, spaCy, psycopg).
**Pin them on first install:** `pip install pip-tools && pip-compile -o requirements.lock requirements.txt`, then commit
`requirements.lock` and `web/package-lock.json`.

## Where to start reading
[docs/00-HANDOFF.md](docs/00-HANDOFF.md) (context) · [docs/PROGRESS.md](docs/PROGRESS.md) (what is built) ·
[docs/architecture/HLD.md](docs/architecture/HLD.md) / [LLD.md](docs/architecture/LLD.md) ·
[docs/02-decision-register.md](docs/02-decision-register.md) (the brief's 13 decisions) · [infra/README.md](infra/README.md)
