# Implementation Plan (Phase 5): milestones, dependencies, backlog, cost, risks

> **As built (29 Nov 2026).** This document records the design as planned. Where the build differs, the current
> truth is in [ARCHITECTURE.md](../ARCHITECTURE.md) and the deviations table in [PROGRESS.md](../PROGRESS.md):
> - **Region and data:** AWS **ap-southeast-2 (Sydney)**, not ap-south-1; **Supabase Postgres**, not Neon; no Redis or
>   Upstash (history and state live in Postgres).
> - **Models:** **OpenRouter** Gemini 2.5 Flash (Claude Haiku backup); the Bedrock path stays in the code but was
>   blocked on the accounts used.
> - **Hosting:** the gateway Lambda serves the web app through API Gateway (CloudFront off); the agent runs on the
>   **AgentCore Runtime**, with an in-process fallback.


Updated 27 Nov 2026 19:35 IST. **Start condition:** approval-checklist sign-off + network access for installs. Every milestone ends with **local gates green**, docs updated, and one clean squash-merge to `main` (user approves pushes).

## 1. Milestones (thin vertical slices)
| M | Objective | Key files | Tests / gate | DoD | Risks |
|---|---|---|---|---|---|
| **M0 Skeleton** (Fri night) | Repo scaffold, docker-compose (postgres, redis, gateway, agent stub, web stub, token issuer), CI (ruff, pytest, web build, tf validate), `.env.example`, seed loader | `docker-compose.yml`, `scripts/load_seed.py`, `gateway/main.py`, `.github/workflows/ci.yml` | `/health` green; seed loads; CI green | `docker compose up` < 5 min from a fresh clone | Network/installs blocked |
| **M1 Capacity core** | Feasibility, claims, holds, expiry, confirm/replace, swap, tiers, data alerts, clock | `capacity/*`, `db/migrations/00x_*.sql`, `config/*.yaml` | Unit tests; **race test + negative control**; `audit/*.sql` + `evidence.py` | 0 double bookings; 11 defects detected | Seed legacy conflicts |
| **M2 Allocator** | CP-SAT + greedy + D4 lane + replay | `capacity/allocate_*.py`, `scenarios/replay.py` | Replay table: CP-SAT vs greedy vs FCFS; 0 priority violations | Objective breakdown shown | Solver modelling time |
| **M3 Gateway + auth** | Routes, RBAC, local token issuer, custom-auth logic (booking code + OTP stub + password), dedupe, rate limits, audit, events | `gateway/*`, `config/rbac.yaml`, `scripts/issue_test_token.py` | RBAC matrix; login-gate tests; idempotency; route-coverage test | All API tests green | Auth complexity |
| **M4 Agent v0** | LangGraph minimal, read tools, prompt-only order; golden set written; run + label failures | `agent/*`, `evals/golden/*` | Golden set run; failure taxonomy doc | 3–4 real failure stories identified | Model keys |
| **M5 Agent v1 + evals** | Stage/route code, tiers wired, placeholders + output guards, i18n (en/hi/hi-Latn/pa) + **own language-ID model**, **Presidio PII masker (custom recognizers)**, LangSmith evaluators + judges, model comparison, ETA-slip model | `agent/*`, `evals/*`, `capacity/risk.py`, `generator/generate.py` | Eval gates (eval-plan §3); PII 0 leaks; tier 100% | v0→v1 scorecard | Time |
| **M6 Console + driver web** | React: driver chat (login, cards, tap, events), console (Gantt, approvals, FYI, tickets, alerts, assisted booking, metrics) | `web/src/*` | Playwright smoke (login → book; approve; assisted book) | Full local e2e demo | UI time → console fallback rule |
| **M7 Scenario run + local load** | `scenarios/run.py` must-show 1–7 + 9 measures; Locust spike (stub LLM) | `scenarios/*`, `load/*` | All pass; measures saved | **LOCAL SIGN-OFF** (user reviews numbers) | — |
| **M8 AWS deploy** | Terraform (state, Cognito, web, api, scheduler, observability, ssm, budgets); agent zip deploy; SNS SMS sandbox | `infra/terraform/*`, `scripts/deploy_agent.sh` | Post-deploy checks (health, auth, e2e, logs, alarms, TLS) | Evidence captured | AgentCore/region/quotas |
| **M9 Deliverables** | PDS, decision register evidence, readout + `roi.py` (user figures), deck, demo recording, README versions, runbook, teardown plan | `docs/*` | Checklist of 6 deliverables | Feature freeze Sun 14:00 respected | — |

**Time plan:**
- Fri 20:00–24:00: M0–M1.
- Sat 08–12: M2–M3.
- Sat 12–20: M4–M5.
- Sat 20–24: M6 (start).
- Sun 08–12: M6–M7 (**local sign-off**).
- Sun 12–14: M8.
- Sun 14:00: **freeze**.
- Sun 14–22: M9.
- Buffer to 23:59.

## 2. Dependency map
M0 → M1 → (M2, M3) → M4 → M5 → M6 → M7 → **local sign-off** → M8 → M9. M9 docs start in parallel from M1, with evidence filled in as it's produced.

## 3. Backlog (top items, in order)
1. Seed loader with legacy flagging and `trip_codes` generation (seed 42).
2. Claims migration + unique index + race test + negative control.
3. Feasibility + ranking + tiers config.
4. CP-SAT model + replay.
5. RBAC yaml + route-coverage test; token issuer.
6. Golden set (28) before agent code.
7. Agent v0, then failures, then v1.
8. PII masker + leak scanners.
9. React driver flow, then console.
10. `run.py` + measures.
11. Terraform modules.
12. Readout/ROI/deck.

## 4. Cost estimate (pilot, to be verified with the AWS calculator before M8; user approves paid resources)
| Item | Estimate | Note |
|---|---|---|
| Lambda + API GW + EventBridge + CloudWatch | ≈ USD 0–3 / month | Free-tier scale |
| S3 + CloudFront | ≈ USD 0–1 | Static SPA |
| Cognito | Free tier (Essentials MAU) | SMS via SNS is charged per message (sandbox, a few messages) |
| AgentCore Runtime | Pay per use, small for demo traffic | Delete after grading |
| Neon / Upstash / LangSmith | Free tiers | — |
| OpenRouter (Gemini Flash) + Bedrock Haiku | ≈ USD 2–5 total incl. evals | Key cap USD 5 |
| **Total** | **≈ USD 5–15** for build + demo | AWS Budgets alerts at 5/10/20 |

## 5. Risk register
| Risk | P | I | Mitigation | Status |
|---|---|---|---|---|
| Network/install access blocked | H | H | Enable Claude network access → new chat; otherwise the user runs installs | **Open** |
| GitHub connector unlinked; git lock files | M | M | User commits/pushes, or grants delete permission in the repo folder | Open |
| Solo time overrun | H | H | Freeze Sun 14:00; cut order (v2.1 §G); local sign-off gate | Open |
| AgentCore/Terraform friction in ap-south-1 | M | H | Zip script; in-Lambda fallback flag | Planned |
| SMS sandbox / DLT limits | H | M | Verified numbers for the demo; password fallback | Planned |
| Bedrock Haiku access delay | M | M | Request now; OpenRouter-only fallback | Open |
| PII leak via telemetry | L | H | Minimisation + masking + scanners, 0-leak gate | Planned |
| Seed data defects confuse the agent | M | M | Data alerts + legacy flags + tier 3 for contradictions | Planned |
| Free-tier limits (Neon/Upstash/LangSmith) | M | M | Pooled connections, sampling during load tests | Planned |

## 6. Status (28 Nov 2026, ~09:45 IST)
| M | Status | Tag | Notes |
|---|---|---|---|
| M0 Skeleton | ✅ | `m0` | CI is phase-aware (web/terraform jobs skip until present) |
| M1 Capacity core | ✅ | `m1` | Race test + negative control green on SQLite |
| M2 Allocator | ✅ (CP-SAT unverified) | `m2` | Greedy + repair default; replay on seed + 35-truck spike |
| M3 Gateway + auth | ✅ service layer / ⚠ HTTP layer unverified | `m3` | FastAPI not installable in the build sandbox |
| M4/M5 Agent + evals | ✅ offline / ⚠ live LLM unverified | `m4`, `m7` | Golden set v0 26/28 → v1 28/28; models trained and evaluated |
| M6 Web | ✅ demo mode | `m6` | 8/8 Playwright; SPA Cognito sign-in not wired yet |
| M7 Scenario run | ✅ | (in `m4`) | Measures in `results/scenario_run.json`; Locust spike not run |
| M8 AWS | ⏸ prepared, **not applied** | `m8` | Waiting for the user's approval and accounts |
| M9 Deliverables | ⏳ | — | Build report done; readout/deck need ROI figures |

**Remaining (in order):** local run of the unverified layers → fixes → live LLM evals + model comparison → SPA Cognito sign-in →
Postgres RLS → nudge job (silent driver) → deploy on approval → readout + deck → recorded demo.

**Risk register update:** network/install risk → retired for the build (worked around), still open for the first local run;
GitHub connector → user pushes from the bundle; new risk: *unverified layers fail on first run* (M, H) → mitigated by thin
FastAPI routes over a tested service layer and by the offline agent runner.
