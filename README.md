# DockSaarthi: dock rescheduling for late drivers (SetuHaul Logistics)

A driver who is running late tells DockSaarthi, in English, Hindi, Hinglish or Punjabi. Within seconds they get
dock slots that actually fit, tap one, and it is booked. **No slot can ever be promised to two trucks.** Cases the
brief reserves for people (safety, penalties, no feasible slot, contradictory data) go to a coordinator with a
ready hand-off record.

**Live pilot:** https://xvgvesw11e.execute-api.ap-southeast-2.amazonaws.com — `/driver` (driver app) ·
`/console` (operations console) · `/api/health`

> **Design rule:** the language model only **understands** the driver and **words** the reply. A deterministic
> engine decides feasibility, ranking, holds and bookings. Code sets the escalation tier; the model can only raise
> it, never lower it.

---

## Highlights

### What the brief asked for, delivered
| Brief deliverable | What we have | Evidence |
|---|---|---|
| Problem definition + data audit | 11 classes of bad data found by query (overweight bookings, unloads longer than slots, unlogged breakdowns, a driver on two trucks, mislabelled ETAs, failed warehouse emails…). Each is shown live in **Data alerts** with how it is guarded | [discovery report](docs/discovery/01-discovery-report.md), `scripts/evidence.py` |
| Decision register (13 decisions) | Each decision with options, choice and evidence | [docs/02-decision-register.md](docs/02-decision-register.md) |
| Working prototype | Driver app + operations console, deployed on AWS, with a one-command local run | this README |
| Scenario run (ends in escalation) | Must-show 1–7 scripted; 0 conflicts, 0 priority-policy violations; ends in the SHP1015 no-slot escalation | `results/scenario_run.json`, `results/scenario_transcript.md` |
| Integrity proof | **50 concurrent requests for one slot → exactly 1 winner, 0 double claims**, on SQLite and Postgres. A negative control (unique index removed) double-books, proving the guard is what works | `results/race_50.json`, `results/race_negative_control.json` |
| Optional scheduling tool | Allocator comparison: first-come-first-served vs greedy + repair vs CP-SAT | `results/replay.json` |

### Beyond the brief
- **Location-aware ETA.** The brief's data has no GPS. Drivers can tap **Share location** (browser permission,
  only on tap), and DockSaarthi computes a **truck-route ETA** to the facility:
  - it uses Geoapify truck routing when a key is set, and otherwise a clearly labelled straight-line estimate;
  - it plans on the later of the route ETA and the driver's own ETA;
  - when the two agree within 15 minutes, the ETA is marked high-confidence;
  - the network has 20 Mumbai landmarks as truck positions and 4 synthetic Mumbai sites, giving the case
    study's **6 facilities / 32 docks**.
- **Decision confidence instead of pass/fail.** Each turn gets a 0–100 score built from evidence: ETA
  disagreement, language doubt, a model/rules disagreement, missing data. The score routes the case:
  - ≥80 → books automatically;
  - ≥60 → books and sends the coordinator an FYI;
  - ≥40 → asks a coordinator for one-tap approval;
  - <40 → opens a human ticket.
- **Full per-turn traces in the console.** For every turn, staff see:
  - the driver's original text and its English translation;
  - what was understood, and by what (model or rules);
  - the PII spans that were masked;
  - the confidence score and its reasons;
  - each option with its wait and why it was ranked there;
  - the reply and its translation;
  - a timing bar per step, and the model cost.
  Drivers see only short, localized facts.
- **Human in the loop that actually hands over.** **Take** on a ticket makes the agent go silent. Staff reply in
  English, and the driver receives it in their own language after a two-version preview that blocks any change
  of number or time.
- **Test from the portal.** Upload a CSV of cases (`evals/samples/portal_test_*.csv`). Every row goes through
  the real pipeline, gets graded, and lands in **Metrics → Testing** next to CI runs, system checks and evals.
- **Our own small models:** a language-ID classifier (95.3% on held-out data) and an ETA-slip risk model
  (AUC 0.726 vs 0.593 baseline), used only to add a safety buffer.
- **Runtime model switching.** Model order and canaries are flags that staff can change without a deploy.
- **Trace linking.** Every turn in the console links to its LangSmith run and its CloudWatch logs. One request ID is
  carried from the gateway into AgentCore, the turn record and LangSmith.
- **Lateness thresholds for every priority.** A slot more than 120 / 180 / 240 / 360 min (CRITICAL / HIGH / NORMAL /
  LOW) after the original appointment needs coordinator approval. It is never booked silently.
- **Coordinator swaps.** In Approvals, propose swapping two confirmed bookings (e.g. a CRITICAL load into a NORMAL
  load's earlier slot). The engine checks both fit, and the swap is atomic and happens only on approval.
- **CloudWatch ops dashboard.** Per-turn metrics (latency, tier-3 hand-offs, model errors, cost, tokens) are
  written as embedded metrics, with a p95 > 10 s alarm.

### Measured on the live pilot
| Measure | Result |
|---|---|
| Turn time p50 / p95 | 2.7 s / 3.7 s |
| Messages understood by the model | 96% (the rule parser covers the rest) |
| Model cost | ≈ $0.0006 per turn (Gemini 2.5 Flash) |
| Golden set | 27/28 (Gemini 2.5 Flash, p50 1.2 s) |
| Conflicting allocations | 0 |

## Hosting and model notes
- **Bedrock was blocked on the AWS accounts used.** On the first account, model access failed account
  verification. On the second, Claude needs an access request and Nova was quota-limited. So the live system uses
  **OpenRouter (Gemini 2.5 Flash, with Claude Haiku as backup)**. The Bedrock path stays in the code: the Bedrock
  models are in `config/models.yaml`, and the client in `agent/models.py` uses botocore. Switching back is a config
  or runtime-flag change once access is granted.
- **AgentCore.** Since 29 Nov the gateway routes driver turns to the **AgentCore Runtime** (`docksaarthi_agent`,
  `AGENT_MODE=agentcore`). The entry point is `runtime.py`, deployed by CI (`scripts/deploy_agentcore.py`), with
  Terraform for the role and bucket. If AgentCore fails, the gateway runs the same agent code in-process, so the
  driver always gets an answer. OpenRouter is called from inside AgentCore. Step-level traces are in LangSmith and the
  console, not in AgentCore's OpenTelemetry view (not instrumented).
- **CloudFront** was waiting on account verification, so API Gateway serves both the app and the API.
  `enable_cloudfront` turns CloudFront on later.

## Architecture
See **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)** for diagrams of the system and of one driver turn.
In short:
- **Request path:** API Gateway → gateway Lambda (FastAPI, RBAC, agent, engine) → Supabase Postgres.
- **Sign-in:** Cognito (drivers: ID + trip code, only with an active trip).
- **Supporting services:** SSM for secrets, EventBridge for hold expiry, CloudWatch for JSON logs with tracebacks,
  audit events and alarms, LangSmith for traces.
- **Deploys:** GitHub Actions with OIDC deploys every push to `main`.

| What runs where | Local (`docker compose`) | Cloud (AWS ap-southeast-2) |
|---|---|---|
| Driver app + console (React) | nginx on :3000 | served by the gateway Lambda |
| Gateway: API, auth, RBAC, agent, engine | FastAPI on :8000 | Lambda (container) behind API Gateway |
| Database | Postgres 16 (or SQLite) | Supabase Postgres |
| Sign-in | local token issuer | Cognito |
| Hold expiry + contention batching | `scheduler` container | EventBridge Scheduler |
| LLM | offline stand-in (`LLM_FAKE=1`) or OpenRouter | OpenRouter |

## Run it yourself
You need **either** Docker Desktop **or** Python 3.12 + Node 20. No AWS account and no API keys are needed.

### Option A: Docker, one command
```bash
git clone https://github.com/aarushisinghalfde/setuhaul-dock-saarthi.git
cd setuhaul-dock-saarthi
docker compose up --build              # older Docker: docker-compose up --build
```
- Open **http://localhost:3000/driver**, **http://localhost:3000/staff** and **http://localhost:3000/admin**.
- `docker compose logs gateway` prints the demo logins: driver IDs with their booking codes, plus the staff
  accounts `neha`, `rohit`, `anita`, `netops` (operations console `/staff`) and `admin` (engineering console `/admin`;
  also needs an authenticator code: run `python -m scripts.admin_mfa` once). Password `change-me-staff`.
- Every start reloads the 4 Aug 2026 snapshot. The scenario clock is pinned at 10:15 IST.

### Option B: Python + Node
```bash
python -m venv .venv
. .venv/bin/activate                     # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env                     # Windows: copy .env.example .env  (offline defaults)
python -m scripts.load_seed              # SQLite demo DB; prints the demo logins
uvicorn gateway.main:app --reload        # API on :8000 (OpenAPI docs at /api/docs)
# second terminal
cd web && npm install && npm run dev     # UI on :5173  (/driver, /console)
```
To use the real model, set `LLM_FAKE=0` and `OPENROUTER_API_KEY` in `.env`. To deploy to your own AWS account,
see [infra/README.md](infra/README.md).

### Demo flow
1. **Driver `DRV006`:** send *"Traffic after Shahpura, reaching around 11:20"*. You get up to 3 slot cards. Tap
   **Hold**, then **Confirm**. Optionally tap **Share location** first.
2. **Driver `DRV015`:** report a delay. No feasible slot exists, so a tier-3 ticket with a hand-off is raised.
3. **Console as `neha`:**
   - Control room: the dock Gantt.
   - Tickets: **Take**, then reply, then **Close**.
   - Conversations: the per-turn trace.
   - Metrics: the brief's 9 measures and test history.
4. **Console → Metrics → Engineering → Test runs:** upload `evals/samples/portal_test_full.csv`.

## Evidence commands (each writes to `results/`)
```bash
pytest -q                          # 127 test functions incl. the 50-way race + negative control
python -m scripts.evidence         # integrity queries: every one must return no rows
python -m scripts.live_check       # normal + spike day, 4 languages, edge cases, race (fresh DB)
python -m scenarios.run            # must-show scenarios 1-7, ends in escalation
python -m scripts.replay           # FCFS vs greedy + repair vs CP-SAT
python -m evals.run                # golden sets in 4 languages; --compare compares models (needs a key)
```

## Codebase at a glance
| Area | Size (approx.) | What |
|---|---|---|
| `capacity/` | 1.5k lines Python | Engine: feasibility, ranking, holds/claims/confirm/swap, tiers, data audit, allocator, route ETA |
| `agent/` | 1.5k lines Python | Turn pipeline, rule parser + LLM understanding, confidence, i18n (4 languages), PII, language ID |
| `gateway/` + `common/` | 2.7k lines Python | FastAPI app, auth + Cognito triggers, RBAC, service layer, test runner, DB/logging/secrets |
| `scripts/`, `scenarios/`, `evals/`, `models/` | 2.2k lines Python + 48 golden-set files | Seed, migrations, evidence, live checks, scenario run, evals, judges, our models |
| `tests/` | 1.4k lines, 127 test functions | Unit, integration, race + negative control, RBAC route test |
| `web/` | 1.5k lines TypeScript | Mobile driver app + operations console (React + Vite) |
| `infra/` | 2.5k lines Terraform + scripts | 10 modules; CI/CD in `.github/workflows` |
| `config/`, `db/` | 0.6k lines YAML + SQL | Policy (scoring, tiers, confidence, RBAC, models, facilities) and migrations |
| `docs/` | ~30 documents | Architecture, decisions, requirements, conversation flows (LOOPs), evaluation plan, progress |

## Links

### Live pilot (AWS ap-southeast-2)
| What | Link |
|---|---|
| Driver app | https://xvgvesw11e.execute-api.ap-southeast-2.amazonaws.com/driver |
| Operations console (coordinators, shift managers) | https://xvgvesw11e.execute-api.ap-southeast-2.amazonaws.com/staff |
| Engineering console (admin only: password + authenticator code) | https://xvgvesw11e.execute-api.ap-southeast-2.amazonaws.com/admin |
| Health check (version, clock, mode, last turn) | https://xvgvesw11e.execute-api.ap-southeast-2.amazonaws.com/api/health |
| Demo logins | `DEMO-LOGINS.md` (local only, git-ignored; ask the team) |
| Reset to clean real-dated data and run every test/eval | `.\scripts\reset_and_evaluate.ps1` (results in the console: Metrics -> Testing) |

### Traces, logs and operations (sign-in needed)
| What | Link |
|---|---|
| LangSmith traces (project `docksaarthi-pilot`; one run per driver turn, same `request_id` as the logs) | https://smith.langchain.com/o/9d205431-5282-478c-abbf-514429bf431f/a/docksaarthi |
| CloudWatch ops dashboard `docksaarthi-pilot-ops` | https://ap-southeast-2.console.aws.amazon.com/cloudwatch/home?region=ap-southeast-2#dashboards/dashboard/docksaarthi-pilot-ops |
| Gateway logs (`/aws/lambda/docksaarthi-pilot-gateway`, JSON, one line per step) | https://ap-southeast-2.console.aws.amazon.com/cloudwatch/home?region=ap-southeast-2#logsV2:log-groups/log-group/$252Faws$252Flambda$252Fdocksaarthi-pilot-gateway |
| CloudWatch alarms | https://ap-southeast-2.console.aws.amazon.com/cloudwatch/home?region=ap-southeast-2#alarmsV2: |
| Gateway Lambda | https://ap-southeast-2.console.aws.amazon.com/lambda/home?region=ap-southeast-2#/functions/docksaarthi-pilot-gateway |
| Agent on AgentCore Runtime | https://ap-southeast-2.console.aws.amazon.com/bedrock-agentcore/home?region=ap-southeast-2 |
| Gateway images (ECR `docksaarthi-pilot-gateway`) | https://ap-southeast-2.console.aws.amazon.com/ecr/private-registry/repositories?region=ap-southeast-2 |
| Cognito user pools | https://ap-southeast-2.console.aws.amazon.com/cognito/v2/idp/user-pools?region=ap-southeast-2 |
| Secrets (SSM Parameter Store, `/docksaarthi/*`) | https://ap-southeast-2.console.aws.amazon.com/systems-manager/parameters?region=ap-southeast-2 |
| Budget (US$20 alert) | https://us-east-1.console.aws.amazon.com/billing/home#/budgets |

### Code and delivery
| What | Link |
|---|---|
| Repository | https://github.com/aarushisinghalfde/setuhaul-dock-saarthi |
| CI and releases (every push to `main`: checks, then image to ECR, Lambda roll, smoke test) | https://github.com/aarushisinghalfde/setuhaul-dock-saarthi/actions |
| Workflows | [.github/workflows/ci.yml](.github/workflows/ci.yml) · [.github/workflows/release.yml](.github/workflows/release.yml) |
| Infrastructure (Terraform, 10 modules) and deploy/teardown scripts | [infra/README.md](infra/README.md) · [infra/scripts/](infra/scripts/) |

## Documentation
| What | Where |
|---|---|
| Architecture overview | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |
| The brief's 13 decisions | [docs/02-decision-register.md](docs/02-decision-register.md) |
| Problem definition, data audit, requirements | [discovery](docs/discovery/01-discovery-report.md) · [PRD](docs/requirements/PRD.md) · [brief conformance](docs/requirements/brief-conformance.md) |
| Design detail | [HLD](docs/architecture/HLD.md) · [LLD](docs/architecture/LLD.md) · [ADRs](docs/architecture/ADRs.md) · [API contract](docs/architecture/API-CONTRACT.md) |
| Sign-in, roles and permissions | [docs/architecture/08-auth-rbac.md](docs/architecture/08-auth-rbac.md) |
| Coordinator-assisted booking | [docs/architecture/09-human-assisted-booking.md](docs/architecture/09-human-assisted-booking.md) |
| Conversation flows (15 LOOPs) | [docs/loops/](docs/loops/) |
| Implementation plan | [docs/planning/IMPLEMENTATION-PLAN.md](docs/planning/IMPLEMENTATION-PLAN.md) |
| Evaluation plan and results | [docs/engineering/eval-plan.md](docs/engineering/eval-plan.md) · `results/` (`eval_report.json`, `scenario_run.json`, `replay.json`, `race_*.json`) |
| Status, evidence, open items | [docs/PROGRESS.md](docs/PROGRESS.md) · [docs/BUILD-REPORT.md](docs/BUILD-REPORT.md) |
| Client readout | [docs/READOUT.md](docs/READOUT.md) |
| Manual QA cases and demo script | [docs/QA-TEST-CASES.md](docs/QA-TEST-CASES.md) · [docs/DEMO-SCRIPT.md](docs/DEMO-SCRIPT.md) |

## Library versions
Python 3.12 (CI) / 3.13 · FastAPI · LangGraph · OR-Tools (CP-SAT) · Presidio + spaCy `en_core_web_sm` ·
scikit-learn 1.9 · psycopg 3.2 · React 19 · Vite · Terraform AWS provider. Lower bounds are in
`requirements.txt` and `web/package.json`.
