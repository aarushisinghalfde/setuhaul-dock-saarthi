# DockSaarthi: Low-Level Design (LLD)

> **As built (29 Nov 2026).** This document records the design as planned. Where the build differs, the current
> truth is in [ARCHITECTURE.md](../ARCHITECTURE.md) and the deviations table in [PROGRESS.md](../PROGRESS.md):
> - **Region and data:** AWS **ap-southeast-2 (Sydney)**, not ap-south-1; **Supabase Postgres**, not Neon; no Redis or
>   Upstash (history and state live in Postgres).
> - **Models:** **OpenRouter** Gemini 2.5 Flash (Claude Haiku backup); the Bedrock path stays in the code but was
>   blocked on the accounts used.
> - **Hosting:** the gateway Lambda serves the web app through API Gateway (CloudFront off); the agent runs on the
>   **AgentCore Runtime**, with an in-process fallback.


**Version:** 1.0 (living doc) · **Updated:** 27 Nov 2026 18:50 IST · **Status:** pre-approval (no code). Items marked **[OPEN]** are listed in §14.

## 1. Repository layout (planned)
```
setuhaul-dock-saarthi/
├─ capacity/            # pure Python, no LLM imports
│  ├─ clock.py feasibility.py occupancy.py claims.py holds.py
│  ├─ allocate_cpsat.py allocate_greedy.py swap.py exceptions.py alerts.py ranking.py
├─ gateway/             # FastAPI (Mangum on Lambda; uvicorn locally)
│  ├─ main.py auth.py rbac.py trips.py dedupe.py ratelimit.py audit.py events.py
│  ├─ routes/{driver,taps,console,assist,internal,health}.py
├─ agent/               # LangGraph on AgentCore
│  ├─ graph.py state.py nodes/{load_context,understand,route,clarify,offer,respond,escalate}.py
│  ├─ tools.py models.py i18n.py guards.py runtime.py
│  ├─ prompts/v1/{system.md,understand.md,respond.md,extract.md,explain.md}
├─ web/                 # React + Vite + TS + Tailwind (+ shadcn)
│  ├─ src/driver/ src/console/ src/auth/ src/i18n/{en,hi,hi-Latn,pa}.json
├─ db/migrations/       # 001_seed_import.sql … plain SQL, applied in order
├─ config/              # scoring.yaml exceptions.yaml rbac.yaml models.yaml facilities.yaml safety_lexicon.yaml
├─ scenarios/run.py     # must-show 1–7, transcripts, 9 measures
├─ evals/               # golden set, evaluators, rubrics, model comparison
├─ generator/generate.py  # seeded synthetic spike data (seed 42)
├─ scripts/             # evidence.py load_seed.py deploy_agent.sh issue_test_token.py
├─ tests/               # unit, api, rbac matrix, race + negative control, triggers, i18n
├─ infra/terraform/     # bootstrap, cognito, web, api, scheduler, observability, ssm, budgets
├─ docker-compose.yml  .env.example  README.md  CLAUDE.md  docs/
```

## 2. Data model (additions to the brief's 18 tables; minimal schema change)
```sql
-- appointments (existing): add columns + extend status CHECK
ALTER TABLE appointments ADD is_legacy boolean DEFAULT false, ADD hold_expires_at timestamptz,
  ADD idempotency_key text UNIQUE, ADD hold_kind text CHECK (hold_kind IN ('DRIVER','SYSTEM'));
-- status ∈ PENDING_CONFIRMATION, CONFIRMED, IN_PROGRESS, COMPLETED, CANCELLED, NO_SHOW, REJECTED, HELD, EXPIRED, RELEASED
CREATE UNIQUE INDEX ux_one_live_hold_per_shipment ON appointments(shipment_id) WHERE status='HELD';

CREATE TABLE slot_claims (
  claim_id bigserial PRIMARY KEY, slot_id text REFERENCES appointment_slots, appointment_id text REFERENCES appointments,
  shipment_id text, claim_kind text CHECK (claim_kind IN ('SINGLE','CONSECUTIVE')),
  unload_start timestamptz, unload_end timestamptz, active boolean NOT NULL DEFAULT true, is_legacy boolean DEFAULT false);
CREATE UNIQUE INDEX ux_one_active_claim_per_slot ON slot_claims(slot_id) WHERE active AND NOT is_legacy;

CREATE TABLE offers (offer_id uuid PRIMARY KEY, session_key text, shipment_id text, slot_ids text[],
  rank int, tier smallint, reason jsonb, snapshot jsonb, expires_at timestamptz, superseded boolean DEFAULT false);
CREATE TABLE trip_codes (code text PRIMARY KEY, shipment_id text UNIQUE REFERENCES shipments, order_reference text, driver_id text, issued_at timestamptz, revoked_at timestamptz);
CREATE TABLE driver_accounts (cognito_sub text PRIMARY KEY, driver_id text UNIQUE REFERENCES drivers, phone text, preferred_lang text, active boolean);
CREATE TABLE staff_accounts (cognito_sub text PRIMARY KEY, contact_id text, role text, facility_ids text[], mfa_required boolean DEFAULT true);
CREATE TABLE conversation_state (session_key text PRIMARY KEY, driver_id text, shipment_id text, mode text CHECK (mode IN ('AGENT','HUMAN')),
  owner_staff_sub text, stage text, lang text, version int, updated_at timestamptz);
CREATE TABLE processed_messages (fingerprint text PRIMARY KEY, external_id text, reply_ref text, seen_at timestamptz);
CREATE TABLE booking_requests (...);   -- contention queue
CREATE TABLE approvals (approval_id uuid PK, kind text /*SWAP,BUMP,AFTER_HOURS,THIRD_PARTY*/, payload jsonb, tier smallint,
  status text, requested_at, decided_by, decided_at, reason);
CREATE TABLE escalation_tickets (ticket_id, tier, reason_code, handoff jsonb, status, facility_id, assignee, sla_due, ...);
CREATE TABLE callback_requests (...); CREATE TABLE assisted_bookings (...);   -- see 09-human-assisted-booking §3
-- outbox (brief p.2 parties): reuse operational_messages; add columns
ALTER TABLE operational_messages ADD audience text CHECK (audience IN ('CARRIER','CONSIGNEE','WAREHOUSE','OPS','DRIVER')), ADD retry_count int DEFAULT 0;
CREATE TABLE fyi_flags (flag_id, tier1_reason, appointment_id, facility_id, created_at, acknowledged_by);
CREATE TABLE data_alerts (alert_id, code, entity_ids, severity, detected_at, action, status);
CREATE TABLE audit_log (audit_id bigserial, at timestamptz, actor_sub text, actor_role text, action text, entity text,
  before jsonb, after jsonb, reason text, request_id text, trace_id text);   -- app role: INSERT/SELECT only
CREATE TABLE scenario_clock (id int PRIMARY KEY CHECK (id=1), mode text, pinned_at timestamptz, offset_s int);
CREATE TABLE facility_config (facility_id PK, changeover_min int DEFAULT 10, gate_to_dock_min int DEFAULT 10,
  driver_hold_s int DEFAULT 180, system_hold_s int DEFAULT 600, contention_window_s int, lane_dock_id text, lane_slot_min int DEFAULT 90);
```
**RLS:** policies on `conversation_state`, `offers`, `escalation_tickets`, `callback_requests` and the driver views, using `current_setting('app.driver_id')` and `app.facility_ids`.

## 3. Capacity engine
### 3.1 Feasibility (`feasibility.py`, all must pass)
```mermaid
flowchart TD
  A[Candidate slot block] --> B{Facility matches destination?}
  B -- no --> X1[Reject]
  B -- yes --> C{Dock type rule passes?<br/>Reefer -> D5, >25t -> D6}
  C -- no --> X1
  C -- yes --> D{Weight <= dock max?}
  D -- no --> X1
  D -- yes --> E{No blocking dock event overlap?<br/>Slot status OPEN}
  E -- no --> X1
  E -- yes --> F{Slot start >= planning ETA + gate buffer?}
  F -- no --> X1
  F -- yes --> G{Occupancy fit?<br/>single/90-min lane/k consecutive}
  G -- no --> X1
  G -- yes --> H{Within facility hours?}
  H -- no --> X1
  H -- yes --> I{Driver window valid?<br/>start >= earliest, end <= latest finish}
  I -- no --> X1
  I -- yes --> J[Feasible option]
```

- Planning ETA uses confidence buffer: `HIGH 0 / MEDIUM 15 / LOW 30` min.
- `needs_approval` is flagged when start is after 21:00.

### 3.2 Ranking for one driver (`ranking.py`; weights in `scoring.yaml`)
`cost = wait_min + 30·needs_approval + 20·others_moved + 5·tight + 15·lane_used_by_normal − 10·preferred_dock`. Top 3 returned, with reason strings.

### 3.3 Allocator: **greedy + transparent score first (baseline), CP-SAT adopted only if the replay shows a measurable gain** (brief p.10)
Brief's job-shop mapping: truck = **job**; dock = **machine**; latest planning ETA = **release time**; gate-in = **available now**; unload duration = **processing time**; appointment = **due time**; truck already unloading = **fixed task**; priority = **weight** on waiting/lateness.

**CP-SAT formulation (`allocate_cpsat.py`):**
```mermaid
flowchart LR
  IN[Feasible blocks from engine] --> DV[Decision vars x[r,s]]
  DV --> C1[Constraint: one block per request<br/>sum_s x[r,s] <= 1]
  DV --> C2[Constraint: slot capacity<br/>sum overlaps <= 1]
  DV --> C3[Soft lane penalty<br/>normal on D4 when long load needs it]
  C1 --> OBJ[Objective]
  C2 --> OBJ
  C3 --> OBJ
  OBJ --> OUT[Allocation plan + score breakdown]
  OUT --> FB{Solved within 2s?}
  FB -- yes --> DONE[Return CP-SAT result]
  FB -- no --> GREEDY[Fallback allocate_greedy]
```

- Objective (weighted/lexicographic): wait time, missed service weighted by priority, moved promises, lane penalties.
- Runtime cap: 2s, 8 workers.

### 3.4 Transactions (Postgres, `SERIALIZABLE` is unnecessary given the unique claims; `READ COMMITTED` + unique indexes + `FOR UPDATE`)

**`hold(offer_id, session)`:**
1. Lazy expiry.
2. Validate the offer: belongs to the session, latest set, not expired, not superseded.
3. Re-check feasibility.
4. INSERT appointment HELD + claims.
5. On unique violation → `SLOT_TAKEN` → re-offer.

**`confirm(hold_id)`:**
1. Lazy expiry.
2. `SELECT … FOR UPDATE` the hold and the current appointment.
3. Deactivate the old claims.
4. Cancel the old appointment (`is_current=0`).
5. `UPDATE hold → CONFIRMED WHERE status='HELD' AND hold_expires_at > now()`.
6. `is_current=1`, `replaced_appointment_id`.
7. Audit + CloudWatch event.

**`swap(approval_id)`:**
1. Lock both appointments in id order.
2. Swap claims (deactivate both, then insert both).
3. Audit both.

**`assist_book(assisted_booking_id)`:** same as hold + confirm, `booking_source='MANUAL_OVERRIDE'`, key `assist:{id}`.

**Expiry:** `UPDATE appointments SET status='EXPIRED' … ; UPDATE slot_claims SET active=false WHERE appointment_id IN (…)`, in every transaction and in the 1-min sweeper.

### 3.5 Exception tiers (`exceptions.py` + `exceptions.yaml`)
Ordered rules, first match wins, highest tier wins on ties.
```mermaid
flowchart TD
  R[Incoming turn + context] --> T3{Tier-3 triggers?}
  T3 -- yes --> O3[T3 Human escalation]
  T3 -- no --> T2{Tier-2 triggers?}
  T2 -- yes --> O2[T2 Approval required]
  T2 -- no --> T1{Tier-1 triggers?}
  T1 -- yes --> O1[T1 Book and inform]
  T1 -- no --> O0[T0 Normal flow]
```

- **T3 examples:** no feasible option, safety flag/lexicon hit, penalty/compensation, contradictory data, notification failure, `clarify_count >= 2`, silent after nudges.
- **T2 examples:** bump/swap of confirmed booking, post-21:00 start, moves another truck, third-party facility, consignee-commitment break.
- **T1 examples:** rebook after miss/cancel, low-confidence ETA, early arrival, normal load using lane, tight timing, dedupe hit.

## 4. Gateway API (v1)
```mermaid
flowchart TD
  subgraph Public
    H1[GET /api/health<br/>GET /api/ready]
    M1[GET /api/me]
  end
  subgraph Driver_scope_own_trip
    D1[POST /api/driver/messages]
    D2[GET /api/driver/events]
    D3[POST /api/driver/offers/{id}/hold]
    D4[POST /api/driver/holds/{id}/confirm]
    D5[POST /api/driver/holds/{id}/release]
    D6[POST /api/driver/callback]
  end
  subgraph Console_scope_facility
    C1[GET /api/console/timeline]
    C2[GET /api/console/approvals]
    C3[POST /api/console/approvals/{id}/decide]
    C4[GET /api/console/tickets<br/>POST ticket actions]
    C5[POST /api/console/threads/{id}/messages]
    C6[POST /api/console/assist/*]
  end
  subgraph Admin_or_Shift_Manager
    A1[POST /api/admin/killswitch]
    A2[POST /api/admin/config and users]
  end
  subgraph Internal_AWS_IAM
    I1[GET /internal/trip appointment rules options]
    I2[POST /internal/sweep<br/>POST /internal/contention-tick]
  end
```

- **Errors:** RFC 7807 problem+json; codes `SLOT_TAKEN`, `OFFER_EXPIRED`, `NOT_ELIGIBLE`, `FORBIDDEN_SCOPE`, `NEEDS_APPROVAL`, `RATE_LIMITED`.
- **Idempotency:** the `Idempotency-Key` header is required on all POSTs that write.

## 5. Agent (LangGraph)
**State (`state.py`):**
`{session_key, driver_id, shipment_id, lang, stage, intent, facts, missing[], clarify_count, offers[], tier, last_tool_results, reply_template_id, reply_vars, safety_flag, request_id}`

**Nodes:**

```mermaid
flowchart TD
  LC[load_context<br/>code] --> U[understand<br/>LLM structured]
  U --> R[route<br/>code]
  R -->|missing facts| CL[clarify<br/>LLM + template]
  R -->|ETA/report delay| RE[record_eta<br/>code]
  R -->|slot request| OF[offer<br/>internal API]
  R -->|status/policy| AS[answer_status / answer_policy<br/>read tools]
  R -->|tier 3| ES[escalate<br/>code]
  CL --> RS[respond<br/>LLM wording + placeholder guard]
  RE --> RS
  OF --> RS
  AS --> RS
  ES --> RS
```

**Tools (closed over the token; no ID arguments):**
- `get_trip_status()`
- `get_current_appointment()`
- `get_facility_rules(topic?)`
- `search_options(earliest?, latest_finish?)`
- `get_ticket_status()`

**Models (`models.yaml` via `init_chat_model`):**
- primary `openrouter:google/gemini-2.5-flash` (8 s), secondary `bedrock:anthropic.claude-haiku` ap-south-1 (6 s);
- otherwise deterministic template + ticket;
- turn cap 25 s; ≤6 tool calls; `max_tokens` capped.

**i18n:**
- Templates `{en, hi, hi-Latn, pa}`.
- Language ID = script check (Devanagari U+0900–097F, Gurmukhi U+0A00–0A7F), then **our own char n-gram classifier** (`gateway/langid.py`, sklearn, <1 MB) for Latin-script text (en vs Hinglish vs romanised Punjabi). Low confidence → profile language.
- **Translation both ways for staff** (LLM): driver → English shown with the original + language badge everywhere staff see driver text; staff → driver language with a two-version preview before send; numbers/times must match (code check). Stored in `chat_messages.translated_text`. Runs after PII masking.
- **The output guard rejects any digit or time outside placeholders.**

## 6. RBAC (`config/rbac.yaml`, excerpt)
```yaml
/api/driver/*:               {roles: [driver], scope: own_trip}
/api/console/approvals/*:    {roles: [coordinator, shift_manager, admin], scope: facility,
                              elevate: {BUMP: [shift_manager, admin], AFTER_HOURS: [shift_manager, admin]}}
/api/console/assist/*:       {roles: [coordinator, shift_manager, admin], scope: facility}
/api/admin/*:                {roles: [admin], extra: {killswitch: [shift_manager, admin]}}
/internal/*:                 {auth: aws_iam, require_driver_jwt: true, read_only: true}
```
A CI test enumerates the FastAPI routes and fails if any route lacks an entry.

## 7. Auth details
```mermaid
sequenceDiagram
  participant Driver
  participant Cognito
  participant AuthLambdas as Custom auth Lambdas
  participant Gateway

  Driver->>Cognito: driver_id + booking_code
  Cognito->>AuthLambdas: define/create challenge
  AuthLambdas->>AuthLambdas: verify active trip + lockout policy
  Cognito-->>Driver: OTP challenge (or password fallback)
  Driver->>Cognito: OTP/password
  Cognito->>AuthLambdas: verify challenge
  AuthLambdas-->>Cognito: allow / deny
  Cognito-->>Driver: access + refresh token
  Driver->>Gateway: Bearer token
  Gateway->>Gateway: role + facility scope enforcement
```

- Pool: Cognito, no self sign-up.
- Token intent: access 60 min, refresh 12 h.
- Local tooling: `scripts/issue_test_token.py` + local JWKS.

## 8. Guardrails implementation map
```mermaid
flowchart LR
  PII[PII guard<br/>Presidio + custom recognizers] --> G1[Masked text to model + telemetry]
  INJ[Injection heuristics<br/>guards.flag_injection] --> G2[Escalate/restrict unsafe flow]
  FACT[Promise/fact guard<br/>guards.check_placeholders] --> G3[Reject mismatched numbers/times]
  SAFE[Safety lexicon<br/>NFKC normalized] --> G4[Safety tier escalation]
  CAPS[Loop + turn caps] --> G5[Bounded runtime]
  RL[Rate limits<br/>driver + OTP] --> G6[Abuse control]
  KS[Kill switch<br/>SSM cached 30s] --> G7[Force human/ticket mode]
```

- Guardrails are defence-in-depth; tool scoping and deterministic checks remain the primary controls.

## 9. Observability and audit
- **Every log line:** JSON with `request_id`, `session_key_hash`, `role`, `route`, `latency_ms`, `tier`, `outcome`.
- **CloudWatch:** metric filters (`audit_event`, `slot_taken`, `escalation`, `login_refused`); alarms (5xx >5%, cost, escalation spike).
- **LangSmith:**
  - run metadata: scenario, lang, model, prompt_version, tier;
  - custom charts: tool calls per trace, unnecessary-scheduling rate, cost per trace, tier distribution.

## 10. Evals harness
```mermaid
flowchart LR
  G[Golden sets<br/>evals/golden/*.yaml] --> E1[Code evaluators]
  G --> E2[LLM judges<br/>rubrics]
  G --> E3[RAGAS faithfulness]
  E1 --> CMP[Model comparison<br/>Gemini Flash vs Claude Haiku]
  E2 --> CMP
  E3 --> CMP
  CMP --> LOOP[v0 failures -> guards -> v1]
```

## 11. Tests
```mermaid
mindmap
  root((Test Coverage))
    Unit
      Feasibility
      Ranking
      CP-SAT micro cases
      Tier rules
      i18n detection
      PII masking
    API
      Route coverage
      Idempotency
    RBAC
      Every role x route
    Concurrency Race
      10/50 hold+confirm
      Partial overlap
      Swap vs hold
      Expiry vs confirm
      Negative control without unique claims index
    Auth Gate
      Allowed
      Refused
      Revoked mid-session
    Scenario
      Must-show 1 to 7
      9 metrics
```

## 12. Infrastructure (Terraform modules)
```mermaid
flowchart TD
  B[bootstrap<br/>state bucket]
  C[cognito<br/>pool clients groups lambdas]
  W[web<br/>S3 + CloudFront + headers + rewrite]
  A[api<br/>HTTP API + JWT + Lambda container in ECR]
  S[scheduler<br/>EventBridge warm + sweep + tick]
  O[observability<br/>logs filters alarms]
  P[ssm<br/>parameters]
  G[budgets<br/>5/10/20 USD]
  B --> C
  B --> W
  B --> A
  B --> S
  B --> O
  B --> P
  B --> G
```

Agent: `scripts/deploy_agent.sh` (zip → S3 → create/update runtime, Py 3.12).

## 13. Config files
`scoring.yaml`, `exceptions.yaml`, `rbac.yaml`, `models.yaml`, `facilities.yaml` (changeover, holds, lane), `safety_lexicon.yaml`, `i18n/*.json`

## 14. Decisions closed on 27 Nov ~19:00 (were open)
```mermaid
mindmap
  root((Closed decisions O1 to O15))
    Runtime and orchestration
      O1 hold TTLs 180s and 10m
      O2 contention trigger demo 60s prod 5m
      O8 clock pinned 4 Aug 2026 10:15 IST
    Platform and security
      O3 cloud DB/cache choice
      O4 PII plan path
      O5 SPA auth library
      O13 retention windows
    Product and UX
      O6 notifications channel
      O12 telegram dropped
      O14 presentation mode live plus backup
      O15 teardown after grading
    Data and evaluation
      O7 seeded synthetic data strategy
      O9 judge model choice
      O10 ROI input source and script
      O11 ETA-slip model bonus
```

## 15. ETA-slip risk model (bonus ML)
```mermaid
flowchart LR
  D[Seeded synthetic history] --> F[Feature build]
  F --> M[Logistic regression<br/>p_miss]
  M --> U1[Planning buffer adjust<br/>0 to 30 min]
  M --> U2[Slot at risk proactive event]
  M --> U3[Risk badge in console]
  U1 --> E[Replay + evaluation]
  U2 --> E
  U3 --> E
  E --> G[Guard: model never books/blocks]
```

## 16. As built (28 Nov 2026)
The build follows this LLD with the deviations listed in `docs/PROGRESS.md` ("As-built deviations"). Key differences:
- **§2 data model:** `appointments` is not altered. New tables (`db/migrations/001_docksaarthi.sql`): `holds`, `slot_claims`
  (unique active claim per slot: the no-double-booking guarantee; `block_start`/`tail_end` record the real unload window),
  `offers`, `approvals`, `escalation_tickets`, `fyi_flags`, `data_alerts`, `audit_log`, `idempotency`, `processed_messages`,
  `conversations`, `conversation_messages` (masked text + English for staff), `driver_events`, `notifications`,
  `trip_codes`, `driver_accounts`, `staff_accounts`, `facility_config`, `scenario_clock`, `settings_flags`; `002_auth.sql`.
- **§3.1 feasibility:** part-way starts, overflow-only changeover, spill from the previous claim's tail, lane guard limited to
  long loads that can use the lane dock, consignee-commitment window, `after`/`before` filters for "slot after 12" and early arrival.
- **§3.3 allocator:** greedy + repair passes; CP-SAT behind a guarded import (2 s, greedy fallback); simulations run in a
  rolled-back transaction with the real rules (`capacity/allocate.py`).
- **§3.4 transactions:** confirm re-checks dock events (LOOP 15); `apply_dock_event` re-plans hit bookings (SLOT_AT_RISK + offers).
- **§5 agent:** nodes are pure functions; `agent/graph.py` runs them offline or as a LangGraph StateGraph; the rule parser is the
  offline/fallback `understand`; replies are i18n templates (27 keys × 4 languages) with optional LLM rewording behind a same-facts guard.
- **§7 auth:** local HS256 (key ≥ 32 bytes) + Cognito CUSTOM_AUTH triggers incl. PreAuthentication trip gate; secrets via SSM names
  resolved at cold start (`common/secrets.py`).
