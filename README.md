# DockSaarthi: dock rescheduling for late drivers (SetuHaul Logistics)

FDE Academy, Mini Project 2. A driver who is running late tells DockSaarthi in English, Hindi, Hinglish or
Punjabi. DockSaarthi re-plans the ETA and offers dock slots that fit, then books the one the driver taps.
**No slot is ever promised to two trucks.** Cases the brief reserves for people go to a coordinator with a
hand-off record: safety, penalties, no feasible slot, and contradictory data.

> The LLM only **understands** the message and **words** the reply. A deterministic engine (rules, ranking,
> CP-SAT for batches) decides feasibility, holds and bookings. Code decides the escalation tier; the model can
> only escalate further, never de-escalate.

## Links
| What | Where |
|---|---|
| Architecture (start here) | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |
| The brief's 13 decisions, with evidence | [docs/02-decision-register.md](docs/02-decision-register.md) |
| Problem definition + data audit | [docs/discovery/01-discovery-report.md](docs/discovery/01-discovery-report.md) · [docs/requirements/PRD.md](docs/requirements/PRD.md) |
| Design detail | [HLD](docs/architecture/HLD.md) · [LLD](docs/architecture/LLD.md) · [ADRs](docs/architecture/ADRs.md) · [API contract](docs/architecture/API-CONTRACT.md) · [UI spec](docs/architecture/UI-SPEC.md) |
| Conversation flows (LOOPs) | [docs/loops/](docs/loops/) |
| Evaluation plan and results | [docs/engineering/eval-plan.md](docs/engineering/eval-plan.md) · [results/](results/) |
| What is built and verified | [docs/PROGRESS.md](docs/PROGRESS.md) · [docs/BUILD-REPORT.md](docs/BUILD-REPORT.md) |
| Design reviews (CTO, staff engineer, security) | [docs/reviews/](docs/reviews/) |
| Cloud deployment | [infra/README.md](infra/README.md) |

## What runs where
| Piece | Local (`docker compose`) | Cloud (AWS, ap-southeast-2) |
|---|---|---|
| Driver app + operations console (React) | nginx on :3000 | served by the gateway Lambda |
| Gateway: API, auth, RBAC, agent | FastAPI on :8000 | Lambda (container) behind API Gateway HTTP API |
| Agent (understand → offer → reply) | in-process | in-process (AgentCore runtime prepared, `AGENT_MODE=agentcore`) |
| Database | Postgres 16 (or SQLite) | Supabase Postgres |
| Sign-in | local token issuer | Cognito (driver ID + trip code; staff password) |
| Hold expiry + contention batching | `scheduler` container (1 min) | EventBridge Scheduler |
| LLM | offline stand-in (`LLM_FAKE=1`) or OpenRouter | OpenRouter Gemini 2.5 Flash, backup Claude Haiku |
| Logs, traces | stdout | CloudWatch (JSON, request IDs, alarms) + LangSmith |

## Run it yourself (reviewers)
You need **either** Docker Desktop **or** Python 3.12 + Node 20. No AWS account and no API keys are needed.

### Option A: Docker, one command
```bash
git clone https://github.com/aarushisinghalfde/setuhaul-dock-saarthi.git
cd setuhaul-dock-saarthi
docker compose up --build
```
- Open **http://localhost:3000/driver** (driver chat) and **http://localhost:3000/console** (staff console).
- `docker compose logs gateway` prints the demo logins: each driver ID with its booking code, plus the staff
  accounts `neha` (coordinator), `rohit`, `anita` (shift manager) and `admin`, all with password `change-me-staff`.
- Every start reloads the 4 Aug 2026 SetuHaul snapshot. The scenario clock is pinned at 10:15 IST.

### Option B: Python + Node
```bash
python -m venv .venv
. .venv/bin/activate                     # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env                     # Windows: copy .env.example .env  (defaults are offline)
python -m scripts.load_seed              # SQLite demo DB; prints the demo logins
uvicorn gateway.main:app --reload        # API on :8000 (OpenAPI docs at /api/docs)
# second terminal
cd web && npm install && npm run dev     # UI on :5173  (/driver, /console)
```

### Use the real model (optional)
In `.env`, set `LLM_FAKE=0` and `OPENROUTER_API_KEY=<your key>`, then restart. The model order lives in
`config/models.yaml`, and staff can switch it at runtime under console → Engineering.

### Try the demo flow
1. **Driver:** sign in as `DRV006` with its booking code and send *"Traffic after Shahpura, reaching around 11:20"*.
   You get up to 3 slot cards. Tap **Hold**, then **Confirm**.
2. **Driver:** sign in as `DRV015` and report a delay. No feasible slot exists, so a tier-3 ticket with a
   hand-off is raised.
3. **Console:** sign in as `neha`.
   - Control room: the dock Gantt.
   - Tickets: **Take** (the agent goes silent), reply in English (the driver receives it translated), **Close**.
   - Conversations: the full trace per turn (what was understood, confidence, options with reasons, timings).
   - Metrics: the brief's 9 measures plus test history.
4. **Console → Metrics → Engineering → Test runs:** upload `evals/samples/portal_test_full.csv`. Every row goes
   through the real pipeline and is graded.

## Evidence (each command writes to `results/`)
```bash
pytest -q                          # unit + integration, incl. a 50-way race on one slot + a negative control
python -m scripts.evidence         # integrity queries over the data: every one must return no rows
python -m scripts.live_check       # dummy-data system check: normal + spike day, 4 languages, edge cases, race
python -m scenarios.run            # the brief's must-show scenarios 1-7 (ends in an escalation) + transcript
python -m scripts.replay           # allocator comparison: FCFS vs greedy vs CP-SAT
python -m evals.run                # golden set (4 languages); add --compare to compare models (needs a key)
```
To show a run on the console's Metrics → Testing panel, set `PUBLISH_DATABASE_URL` to that console's database.

## Layout
| Path | What |
|---|---|
| `capacity/` | The engine: feasibility, ranking, holds/claims/confirm/swap, exception tiers, data audit, allocator, route ETA |
| `agent/` | LangGraph-style nodes, rule parser + LLM understanding, decision confidence, i18n templates, PII masking, language ID |
| `gateway/` | FastAPI app, auth (trip code, Cognito triggers), deny-by-default RBAC, service layer, test-run uploader, Lambda entry |
| `common/` | DB access (SQLite/Postgres), clock, config, structured logs, secrets |
| `config/` | YAML policy: facilities, scoring weights, exception tiers, confidence bands, RBAC, models, safety words |
| `db/migrations/` | Postgres/SQLite schema additions on top of the client snapshot |
| `data/` | The SetuHaul snapshot (SQLite) and the schema docs supplied with the brief |
| `models/` | Our small models: language ID (char n-gram), ETA-slip risk (logistic regression) |
| `scenarios/`, `evals/`, `scripts/`, `tests/` | Scenario run, golden sets and judges, operational scripts, pytest suite |
| `web/` | React + Vite: mobile driver app and operations console |
| `infra/` | Terraform (AWS), deploy scripts, Lambda Dockerfile |
| `docs/` | Architecture, decisions, requirements, LOOP flows, reviews, progress |

## Release and operate
Every push to `main` runs `.github/workflows/release.yml`:
1. checks: pytest, Postgres smoke + system check, web build, Terraform validate, secret scan;
2. build and push the gateway image;
3. run the DB migrations;
4. roll the Lambda;
5. run a smoke test.

Risky changes ship behind runtime flags (`/api/admin/flags`). Infrastructure changes are made from a laptop with
`terraform plan`, a review, then `apply`. See [infra/README.md](infra/README.md).

## Library versions
Python 3.12 (CI) / 3.13 · FastAPI · LangGraph · OR-Tools · Presidio + spaCy `en_core_web_sm` · scikit-learn 1.9 ·
psycopg 3.2 · React 19 · Vite. Exact lower bounds are in `requirements.txt` and `web/package.json`.
