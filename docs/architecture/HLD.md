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
```mermaid
flowchart TD
  P1[LLM talks/extracts/explains only<br/>never books/ranks/tiers]
  P2[Coordinator tool first<br/>shared capacity engine]
  P3[Flow enforced in code<br/>not prompt-only]
  P4[Identity from verified token<br/>tools closed over token]
  P5[DB-level integrity guarantees<br/>race-tested incl negative control]
  P6[Evals from real failures<br/>v0 -> guards -> v1]
  P7[Local-first validation before cloud]
  P8[Keep it simple: no RAG, one agent, SQL-first]
```

## 3. Actors and roles
```mermaid
flowchart LR
  D[Driver - active trip<br/>role: driver] --> DA[Own trip actions:<br/>hold/confirm/callback]
  C[Coordinator<br/>role: coordinator] --> CA[Facility-scoped console:<br/>approvals/tickets/assist]
  S[Shift manager<br/>role: shift_manager] --> SA[Cross-facility + elevated approvals<br/>+ kill switch]
  A[Ops lead<br/>role: admin] --> AA[Global config/users/full access]
  X[Service principals<br/>IAM roles] --> XA[Agent read-only internal routes<br/>scheduler and CI tasks]
```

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
```mermaid
flowchart TD
  SPA[React SPA<br/>driver + console]
  GW[Gateway Lambda / FastAPI<br/>auth RBAC Presidio dedupe audit]
  ENG[Capacity engine<br/>feasibility claims allocator tiers]
  AG[Agent / LangGraph<br/>understand route clarify respond]
  DB[(Postgres<br/>system of record)]
  R[(Redis<br/>TTL history + rate limits)]
  CG[Cognito<br/>driver + staff auth]
  OBS[Observability<br/>LangSmith + CloudWatch + audit_log]

  SPA --> GW
  CG --> GW
  GW --> ENG
  ENG --> DB
  GW --> DB
  GW --> R
  GW --> AG
  AG --> GW
  GW --> OBS

  N1[Must-never:<br/>SPA no AWS keys/localStorage tokens]
  N2[Must-never:<br/>Gateway never trust client identity]
  N3[Must-never:<br/>Engine never import LLM code]
  N4[Must-never:<br/>Agent never write/rank/tier]
  N5[Must-never:<br/>Redis not source of truth]
  N6[Must-never:<br/>Cognito no self sign-up]
```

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
```mermaid
flowchart TD
  IN[Turn outcome] --> T3{Tier-3 trigger?}
  T3 -- yes --> B3[T3 Major escalation<br/>ticket hand-off chat/callback/assist]
  T3 -- no --> T2{Tier-2 trigger?}
  T2 -- yes --> B2[T2 Needs approval<br/>system hold 10m, approve/reject]
  T2 -- no --> T1{Tier-1 trigger?}
  T1 -- yes --> B1[T1 Book and inform<br/>auto-book + FYI]
  T1 -- no --> B0[T0 Normal<br/>agent + tap]
```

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
```mermaid
mindmap
  root((NFR Gates))
    Safety and Integrity
      Double bookings = 0
      Cross-driver/facility leak = 0
      PII in traces = 0
      Tier accuracy = 100%
    Quality
      Injection caught >= 95%
      Faithfulness >= 0.9
      Reply language match = 100%
      Unnecessary scheduling calls <= 5%
    Performance and Cost
      p95 first reply < 6s
      Turn cap = 25s
      Cost per resolved exception < USD 0.02
```

## 10. Deployment view
```mermaid
flowchart LR
  L[Local environment<br/>docker-compose<br/>gateway + agent + web + db + scheduler] --> G[Local evaluation gates]
  G --> C{All gates pass?}
  C -- no --> L
  C -- yes --> A[AWS deployment via Terraform + CI image release]
  A --> E[External managed services<br/>LangSmith OpenRouter etc]
```

## 11. Decision index
```mermaid
flowchart TD
  IDX[Decision index]
  IDX --> C1[Core architecture<br/>04-solution-blueprint-v2.md<br/>05-blueprint-v2.1-changes.md]
  IDX --> C2[Auth RBAC<br/>08-auth-rbac.md]
  IDX --> C3[Tiers and assisted flow<br/>09-human-assisted-booking.md]
  IDX --> C4[Brief 13 decisions<br/>../02-decision-register.md]
  IDX --> C5[Workflow loops<br/>../loops/]
  IDX --> C6[Closed O1 to O15 + ML<br/>LLD.md sections 14 to 15]
  IDX --> C7[Presentation + ROI script<br/>scripts/roi.py]
```

## 12. As built (28 Nov 2026)
Built and evaluated locally; nothing deployed. Status and numbers: `docs/BUILD-REPORT.md`. Differences from §4–§7:
```mermaid
flowchart TD
  AB[As-built deltas]
  AB --> D1[Containers<br/>offline runner + rule-parser fallback]
  AB --> D2[Data<br/>brief tables unchanged + holds/claims/support tables]
  AB --> D3[Capacity<br/>lane timing, part-way starts, overflow-only changeover]
  AB --> D4[Allocator<br/>greedy+repair default, guarded CP-SAT]
  AB --> D5[Dock events<br/>apply_dock_event replans impacted bookings]
  AB --> D6[Notifications<br/>outbox notifications table on booking changes]
  AB --> D7[Security<br/>trip gate + lockout + RBAC checks; RLS and SPA Cognito wiring pending]
  AB --> D8[Offline gates<br/>double-booking 0, tier accuracy 7/7, language 6/6]
```
