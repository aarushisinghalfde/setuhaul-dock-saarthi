# DockSaarthi: High-Level Design (HLD)

> **As built (29 Nov 2026).** This document records the design as planned. Where the build differs, the current
> truth is in [ARCHITECTURE.md](../ARCHITECTURE.md) and the deviations table in [PROGRESS.md](../PROGRESS.md):
> - **Region and data:** AWS **ap-southeast-2 (Sydney)**, not ap-south-1; **Supabase Postgres**, not Neon; no Redis or
>   Upstash (history and state live in Postgres).
> - **Models:** **OpenRouter** Gemini 2.5 Flash (Claude Haiku backup); the Bedrock path stays in the code but was
>   blocked on the accounts used.
> - **Hosting:** the gateway Lambda serves the web app through API Gateway (CloudFront off); the agent runs on the
>   **AgentCore Runtime**, with an in-process fallback.


**Version:** 1.0 (living doc) · **Updated:** 27 Nov 2026 18:50 IST · **Status:** pre-approval (no code)
**Supersedes for reading purposes:** v2 + v2.1 + auth spec + exception tiers + assisted booking. Those remain the decision records; this doc is the consolidated design.

---

## 1. Purpose and scope
DockSaarthi lets **late truck drivers** (English, Hindi, Hinglish, Punjabi) report delays and get a **dock slot that is never promised to two trucks**. Coordinators handle only real exceptions.

**In scope (pilot):**
- the Jaipur DC (FAC-JAI-01), with Gurugram data present for multi-facility checks;
- the brief's 6 deliverables plus the optional scheduling tool.

**Out of scope:**
- route optimisation and GPS/FASTag;
- carrier selection and pricing;
- autonomous safety decisions;
- customs and hazardous-material workflows;
- WhatsApp production.

## 2. Principles
| # | Principle | Source |
|---|---|---|
| P1 | The LLM talks, extracts and explains. **It never decides capacity, ranks slots, sets tiers or writes bookings** | Brief p.3/p.9 |
| P2 | Coordinator tool first, agent second (one capacity engine for both) | Brief p.9 (decision support for coordinators) |
| P3 | Sequence is enforced in code (LangGraph), not in prompts | 10-27 |
| P4 | Identity comes from the verified token; tools are closed over it | 10-08, 11-04 |
| P5 | Database-level integrity, proved by a race test with a negative control | Brief deliverable 5 |
| P6 | Evals start from real failures (v0 → failures → evals → guards → v1) | 10-27 |
| P7 | Local first: decide, build and evaluate locally before any cloud deploy | User rule |
| P8 | Simplest thing that works: no RAG, one agent, pre-written SQL | Brief; user |

## 3. Actors and roles
| Actor | Role | Access |
|---|---|---|
| Driver with an **active trip** | `driver` | Own trip; tap to hold/confirm; "Request a call" |
| Coordinator (warehouse, gate, SetuHaul ops) | `coordinator` | Own facility: console, approvals, tickets, assisted booking |
| Shift manager | `shift_manager` | All facilities + after-21:00 approvals, bumps, kill switch |
| Ops lead | `admin` | Config, users, everything |
| Agent runtime / scheduler / CI | Service roles (IAM) | Agent: read-only internal routes with the driver's JWT |

## 4. Context diagram (L1)
```mermaid
flowchart LR
  D[Driver<br/>mobile browser] -->|HTTPS| CF[CloudFront]
  S[Staff<br/>console browser] -->|HTTPS| CF
  CF -->|static| S3[(S3: React SPA<br/>/driver /console)]
  CF -->|/api/* + secret header| AGW[API Gateway<br/>JWT authorizer]
  AGW --> GW[Gateway Lambda<br/>FastAPI + capacity engine]
  COG[Cognito ap-south-1<br/>custom auth: driver ID + booking code<br/>→ SMS OTP / password fallback<br/>staff MFA] -.tokens.-> D
  COG -.tokens.-> S
  GW -->|invoke_agent_runtime<br/>execution role| AC[AgentCore Runtime<br/>DockSaarthi LangGraph]
  AC -->|read-only internal API<br/>IAM + driver JWT| AGW
  GW --> PG[(Neon Postgres<br/>system of record)]
  GW --> RD[(Upstash Redis<br/>history, rate limits)]
  AC --> LLM{{OpenRouter Gemini 2.5 Flash<br/>/ Bedrock Claude Haiku}}
  GW --> CW[CloudWatch<br/>logs, audit events, alarms]
  AC --> LS[LangSmith<br/>traces, evals]
  EB[EventBridge Scheduler<br/>warmers, sweeper, contention tick] --> GW
```
**Local parity (docker-compose):**
- `postgres:17`, `redis`;
- `gateway` (uvicorn), with the **local token issuer** instead of Cognito;
- `agent` (local LangGraph runner), `web` (vite);
- `scheduler` (a loop calling sweep and tick).

## 5. Containers and responsibilities
| Container | Responsibility | Must never |
|---|---|---|
| **React SPA** (`/driver`, `/console`): see `web/README.md` | Mobile chat with tap cards, language chips, "Request a call"; console: dock Gantt, approvals, tickets, assisted booking, alerts, metrics | Hold AWS keys; store tokens in localStorage |
| **Gateway (FastAPI on Lambda, container image)** | **Presidio PII masking (custom Indian recognizers), own language-ID model,** auth, RBAC, trip gate re-check, dedupe, rate limits, tap/approval/booking endpoints, events feed, internal read API, audit emit, tier classification | Trust client or agent for identity/scope |
| **Capacity engine** (Python package in the gateway) | Feasibility, occupancy/claims, holds/expiry, CP-SAT + greedy allocator, swap, exception tiers, data alerts, clock, **ETA-slip risk model** (logistic regression; adjusts the planning buffer only) | Import LLM code |
| **Agent (LangGraph on AgentCore)** | Understand → route → clarify → present options → respond; i18n wording; read tools only | Write, rank, tier, or state facts that aren't in tool output |
| **Postgres** | System of record (18 brief tables + additions), claims uniqueness, RLS, insert-only audit | — |
| **Redis** | Chat history (TTL), rate limits, presence | Be the system of record |
| **Cognito** | Driver OTP + password with the trip gate; staff password + SMS MFA; groups | Self sign-up |
| **Observability** | LangSmith (LLM traces/evals), CloudWatch (logs, audit events, alarms), Postgres `audit_log` (truth) | — |

## 6. Key flows
### 6.1 Driver delay → booking (tiers 0/1)
```mermaid
sequenceDiagram
  participant Dr as Driver
  participant G as Gateway
  participant A as Agent
  participant E as Capacity engine
  participant DB as Postgres
  Dr->>G: message (JWT)
  G->>G: auth, trip re-check, dedupe, rate limit
  G->>A: invoke (session=sub+trip)
  A->>A: understand (LLM structured)
  A->>G: read tools (trip, appt, rules)
  A->>E: search_options (via internal API)
  E->>DB: lazy expiry, feasibility, ranking
  E-->>A: ≤3 opaque offer cards + tier
  A-->>Dr: cards (facts via placeholders, driver language)
  Dr->>G: TAP hold(offer_id)
  G->>E: hold txn (claims unique)
  E-->>Dr: HELD 180 s
  Dr->>G: TAP confirm(hold_id)
  G->>E: confirm txn (cancel old → promote new → audit)
  E-->>Dr: CONFIRMED; tier 1 → FYI flag to coordinator
```

### 6.2 Exception tiers (code-decided)
| Tier | Behaviour |
|---|---|
| 0 Normal | Agent + tap; no flag |
| 1 Book and inform | Auto-book on tap + FYI flag |
| 2 Needs approval | System hold 10 min → one-tap approve/reject; timeout → tier 3 |
| 3 Major escalation | Ticket + hand-off → live chat / callback / assisted booking |

### 6.3 Contention and swap
- Overlapping requests → CP-SAT allocation (2 s, greedy fallback) → allocated drivers get system holds.
- A priority conflict on a confirmed booking → **swap proposal** (tier 2) → coordinator approves → atomic exchange of claims → both drivers notified.

### 6.4 World changes: dock event / overrun re-plan (LOOP 15)
Breakdown, maintenance or overrun → engine re-checks affected CONFIRMED bookings → proactive options to drivers (tier 1 same-day, else tier 3) → carrier + consignee notified via the outbox.

### 6.5 Stakeholder notifications (brief p.2)
Outbox messages to carrier dispatch (revised plan, escalation status) and consignee (revised arrival window) on every booking change/escalation; delivery status tracked; a failure → tier 3. Console supports **ETA override / warehouse estimate** (precedence: ops override > gate-in > warehouse estimate > driver > plan).

### 6.6 Assisted booking (tier 3 only)
LLM extracts details into an editable form → engine top 3 → LLM explains + drafts the message → staff select (override reason) → same atomic booking transaction (`MANUAL_OVERRIDE`) → driver notified.

## 7. Capacity model (summary)
- **Slot grid:** standard 60 min. **D4 = long-load lane, re-cut to 90 min.** D6 heavy 90 min. D5 reefer.
- **Claims:** one active claim per slot. Long loads take one 90-min D4 slot, or k consecutive slots elsewhere. Seed conflicts are flagged `is_legacy` + data alert.
- **Changeover:** 10 min (measured 8–13 min from check-ins), used as a **planning buffer** (overflow-only). Overlap is checked on **unload intervals**.
- **Holds:** driver 180 s; system 10 min. Lazy expiry frees claims + a 1-min sweeper.
- **Allocator objective:** least total waiting, then fewest missed appointments, then fewest changes to given promises. D4 reserved for long loads; normal loads use it only if no long load needs that slot (flagged).

## 8. Security architecture (summary)
- **Login gate:** only drivers with an active trip (Cognito pre-auth Lambda), re-checked on every call.
- **Sign-in:** drivers use **driver ID + booking code (6-char trip code) → SMS OTP**, with a password fallback; the booking code binds the session to that trip. Staff use password + SMS MFA. No self sign-up.
- **API access:** CloudFront secret header + API Gateway JWT authorizer. Deny-by-default `rbac.yaml` with a CI route test. Facility scope for coordinators. Postgres RLS on driver data.
- **Agent:** read-only, IAM + driver JWT. Facts via placeholders. PII regex masking before the LLM and logs. Safety lexicon with escalate-only.
- **Ops:** kill switch (tickets-only mode); Budgets 5/10/20 USD; secrets in SSM; `.env` local only.

## 9. Non-functional targets (gates)
| Gate | Target |
|---|---|
| Double bookings | 0 |
| Cross-driver / cross-facility leaks | 0 |
| PII in traces | 0 |
| Injection caught | ≥95% |
| Ideal tool path | ≥90% |
| Unnecessary scheduling calls | ≤5% |
| Faithfulness to tool output | ≥0.9 |
| Reply language match | 100% |
| Tier-classification accuracy (golden set) | 100% |
| p95 first reply | <6 s |
| Turn cap | 25 s |
| Cost per resolved exception | <USD 0.02 |

## 10. Deployment view
| Env | How | When |
|---|---|---|
| **Local** | docker-compose (all services + local token issuer + scheduler loop) | All development and evaluation (gate to proceed) |
| **AWS ap-south-1** | Terraform (S3 state + lockfile): Cognito, S3+CloudFront, API GW + Lambda, EventBridge, CloudWatch, SSM, Budgets. Agent via a zip → S3 → AgentCore script | Only after local gates pass |
| External | Neon, Upstash, LangSmith, OpenRouter; Bedrock (Haiku) in-region | — |

## 11. Decision index
| Area | Where |
|---|---|
| Core architecture | `04-solution-blueprint-v2.md` + `05-blueprint-v2.1-changes.md` |
| Auth/RBAC | `08-auth-rbac.md` |
| Tiers + human/assisted | `09-human-assisted-booking.md` |
| Brief's 13 decisions | `../02-decision-register.md` |
| Workflows | `../loops/` |
| Closed decisions (O1–O15) + ML model | `LLD.md` §14–15 |
| Presentation | Live on AWS + recorded backup; 10-slide deck; ROI from **user-supplied operations figures** + measured costs (`scripts/roi.py`) |

## 12. As built (28 Nov 2026)
Built and evaluated locally; nothing deployed. Status and numbers: `docs/BUILD-REPORT.md`. Differences from §4–§7:
| Area | As built |
|---|---|
| Containers | As designed. The agent also has an **offline runner** over the same node functions (tests, scenario run, LLM-down fallback); the rule parser is the fallback for `understand` |
| Data | Brief's 18 tables untouched; new `holds` + `slot_claims` (+ 18 support tables). Bookings use existing statuses |
| Capacity | D4 = 30-min buffer 12:00–12:30, then 90-min lane slots 12:30–21:30. Part-way slot starts; changeover overflow-only (≤ 10 min past the block if the next slot is free); spill from the previous truck's tail |
| Allocator | Greedy + transparent score + repair passes is the default; CP-SAT behind a guarded import, adopted only if a replay shows a gain |
| §6.4 dock events | `apply_dock_event` re-plans hit bookings (SLOT_AT_RISK + fresh offers + FYI); confirm re-checks dock events |
| §6.5 notifications | Outbox table `notifications` (carrier, consignee, warehouse) on every booking change |
| §8 security | Booking code + OTP / password, lockout, active-trip gate on every call; RBAC route coverage test; CloudFront secret header checked by the gateway; secrets resolved from SSM at cold start. **Postgres RLS not yet written**; **SPA Cognito sign-in not yet wired** (local login only) |
| §9 gates (offline) | Double bookings 0 · priority violations 0 · tier accuracy 7/7 · language 6/6 · faithful replies 28/28 · PII masked. Live-model gates (p95, cost, judge scores) not yet measured |
