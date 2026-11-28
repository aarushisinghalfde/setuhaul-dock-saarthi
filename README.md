# DockSaarthi: SetuHaul driver-exception and dock-rescheduling service

FDE Academy Mini Project 2 (SetuHaul Logistics). A driver who is running late chats with DockSaarthi in English,
Hindi, Hinglish or Punjabi and gets a dock slot that is never promised to two trucks. The LLM only understands
and words replies; a deterministic engine decides feasibility, holds and bookings; people handle what the brief
reserves for people (safety, penalties, no-slot cases, contradictory data).

> **Status (28 Nov 2026):** runs locally (offline, one command) and live on AWS ap-south-1 (Lambda + API Gateway +
> Cognito + AgentCore, Supabase Postgres). Every push to `main` is tested, built and deployed (`infra/README.md`).

## Run it locally (for reviewers)

**Option A: Docker, one command, no keys, no AWS** (Docker Desktop):
```bash
docker compose up --build
```
Open **http://localhost:3000/driver** (driver chat) and **http://localhost:3000/console** (staff console).
`docker compose logs gateway` prints the demo logins: each driver ID with its booking code, and the staff accounts
(`neha`, `rohit`, `anita`, `admin`; password `change-me-staff`). Every start reloads fresh demo data.
The model is a deterministic offline stand-in (`LLM_FAKE=1`); to use the real one, copy `.env.example` to `.env`
and set `LLM_FAKE=0` and `OPENROUTER_API_KEY`.

**Option B: Python + Node, no Docker** (Python 3.12, Node 20):
```bash
python -m venv .venv && . .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python -m scripts.load_seed                          # SQLite demo DB + prints the demo logins
uvicorn gateway.main:app --reload                    # API on :8000 (docs at /api/docs)
cd web && npm install && npm run dev                 # UI on :5173 (/driver, /console)
```
`cd web && npm run dev:mock` shows the UI with recorded engine output and no backend at all.

**See the evidence** (each writes to `results/`):
```bash
pytest -q                          # 145 tests incl. a 50-way race on one slot + negative control
python -m scripts.live_check       # dummy-data system check: normal day + stress day, 4 languages, edge cases
python -m scenarios.run            # the brief's must-show scenarios 1-7 + transcript
python -m evals.run                # golden set in 4 languages
python -m scripts.evidence         # integrity queries (must all be empty)
python -m scripts.replay           # FCFS vs greedy vs CP-SAT allocator comparison
```
To show any of these runs on the console's **Metrics → Testing** section, set `PUBLISH_DATABASE_URL` to the
console's database first (PowerShell: `$env:PUBLISH_DATABASE_URL = <DATABASE_URL from .env.cloud>`). Each run is
stored with its time and code version in `eval_runs`; without the variable nothing is published.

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
| Capacity engine, race proof, allocator, data audit, agent (rules mode), i18n, PII, language ID, auth, RBAC | **Verified**: 145 pytest on Windows + CI |
| Postgres path: seed, migrations, every console/driver read path, dummy-data check, 50-way race | **Verified** in CI on Postgres 16 |
| AWS: Lambda gateway + web, API Gateway, Cognito sign-in (driver + staff), console, CI/CD | **Live** (28 Nov) |
| AgentCore runtime, live LLM quality (Gemini vs Haiku), load test | **In progress** (see docs/PROGRESS.md) |
| `docker compose up` after the 28 Nov simplification (no Redis/Presidio containers) | Written; run it once before the demo |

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
