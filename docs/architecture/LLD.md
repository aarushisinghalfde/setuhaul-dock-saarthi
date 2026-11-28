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
| Rule | Detail |
|---|---|
| Facility | Matches the shipment's destination facility |
| Dock type | Reefer → D5 (RULE003); >25 t → D6 (RULE004) |
| Weight | Load weight ≤ dock maximum |
| Dock events | No breakdown or maintenance overlapping the unload interval; slot status OPEN |
| Earliest start | Slot start ≥ planning ETA + gate-to-dock. Planning ETA = ETA + {HIGH 0, MEDIUM 15, LOW 30} min or the range's late end, + 10 min if the previous claim on that dock is "tight" |
| Occupancy | Unload fits the slot (or 90-min D4 slot), or k consecutive free slots on the same dock |
| Hours | Within facility hours. Start after 21:00 → `needs_approval` (tier 2) |
| Driver window | Earliest start ≤ slot start; unload end + exit ≤ latest finish |

### 3.2 Ranking for one driver (`ranking.py`; weights in `scoring.yaml`)
`cost = wait_min + 30·needs_approval + 20·others_moved + 5·tight + 15·lane_used_by_normal − 10·preferred_dock`. Top 3 returned, with reason strings.

### 3.3 Allocator: **greedy + transparent score first (baseline), CP-SAT adopted only if the replay shows a measurable gain** (brief p.10)
Brief's job-shop mapping: truck = **job**; dock = **machine**; latest planning ETA = **release time**; gate-in = **available now**; unload duration = **processing time**; appointment = **due time**; truck already unloading = **fixed task**; priority = **weight** on waiting/lateness.

**CP-SAT formulation (`allocate_cpsat.py`):**
| Element | Formulation |
|---|---|
| Decision variables | Boolean `x[r,s]` = request r takes the slot block starting at s (blocks pre-computed from feasibility) |
| One block per request | Σ_s x[r,s] ≤ 1, plus a `served[r]` indicator |
| Slot capacity | Σ_(r,s covering slot) x ≤ 1 per slot, including existing active claims as fixed |
| Lane rule | For normal r on a D4 slot needed by any long request in the horizon, penalty `lane_pen` (soft) |
| Objective (lexicographic via weights) | min `W1·Σ wait(r,s)·x + W2·Σ (1−served[r])·prio(r) + W3·Σ moved_promises + Σ lane_pen` |
| Limits | Time limit 2 s, 8 workers. On timeout or infeasible → `allocate_greedy` (priority class → planning ETA → request time) |
| Output | Allocations + objective breakdown (shown in the console and the replay) |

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

| Tier | Rules |
|---|---|
| 3 | No feasible option; safety lexicon hit OR LLM `safety_flag`; penalty/compensation; regulated/emergency load; contradictory data (driver/vehicle on 2 active trips, overweight booking); notification failure; clarify_count ≥ 2; silent after 2 nudges; model down with no options |
| 2 | Bump/swap of CONFIRMED; start after 21:00; moves another truck; third-party facility; **revised arrival breaks a consignee commitment (CRITICAL/HIGH past its due window)** |
| 1 | Rebook after missed or cancelled slot; LOW-confidence ETA; early arrival; lane used by a normal load; tight; dedupe hit |
| 0 | Otherwise |

## 4. Gateway API (v1)
| Method | Route | Auth (role → scope) | Purpose |
|---|---|---|---|
| GET | `/api/health`, `/api/ready` | none / internal | Liveness / readiness |
| GET | `/api/me` | any | Role, trips, language |
| POST | `/api/driver/messages` | driver (own trip) | Send a message → agent reply (cards) |
| GET | `/api/driver/events?since=` | driver | Poll: holds, approvals, confirmations, nudges |
| POST | `/api/driver/offers/{id}/hold` | driver | Tap hold |
| POST | `/api/driver/holds/{id}/confirm` | driver | Tap confirm |
| POST | `/api/driver/holds/{id}/release` | driver | Release |
| POST | `/api/driver/callback` | driver | "Request a call" |
| GET | `/api/console/facilities/{id}/timeline` | coordinator+ (facility) | Dock Gantt |
| GET | `/api/console/queue` · `/fyi` · `/alerts` · `/tickets` | coordinator+ | Work queues |
| POST | `/api/console/approvals/{id}/decide` | coordinator+ (tier 2; bump/after-hours → shift_manager+) | Approve/reject |
| POST | `/api/console/tickets/{id}/take` · `/close` · `/handback` | coordinator+ | Human thread ownership |
| POST | `/api/console/threads/{id}/messages` | coordinator+ (owner) | Staff ↔ driver chat |
| POST | `/api/console/assist` → `/extract` → `/recommend` → `/explain` → `/book` | coordinator+ | Assisted booking steps |
| POST | `/api/admin/killswitch` · `/config/*` · `/users/*` | shift_manager / admin | Ops controls |
| GET | `/internal/trip`, `/internal/appointment`, `/internal/rules`, `/internal/options` | **AWS_IAM (agent) + driver JWT** | Agent read tools |
| POST | `/internal/sweep`, `/internal/contention-tick` | AWS_IAM (scheduler) | Jobs |

- **Errors:** RFC 7807 problem+json; codes `SLOT_TAKEN`, `OFFER_EXPIRED`, `NOT_ELIGIBLE`, `FORBIDDEN_SCOPE`, `NEEDS_APPROVAL`, `RATE_LIMITED`.
- **Idempotency:** the `Idempotency-Key` header is required on all POSTs that write.

## 5. Agent (LangGraph)
**State (`state.py`):**
`{session_key, driver_id, shipment_id, lang, stage, intent, facts, missing[], clarify_count, offers[], tier, last_tool_results, reply_template_id, reply_vars, safety_flag, request_id}`

**Nodes:**

| Node | Type | Job |
|---|---|---|
| `load_context` | code | Load trip, appointment, ETA and language |
| `understand` | LLM, structured output | Produce `{intent, facts, missing, policy_q, safety_flag}` |
| `route` | code | Pick the path, including the tier pre-check |
| `clarify` | LLM wording + template | Ask for missing facts (≤2) |
| `record_eta` | code | Write the ETA update |
| `offer` | code via internal API | Fetch options |
| `answer_status` / `answer_policy` | read tools | Status and policy answers |
| `escalate` | code | Tier 3 hand-off |
| `respond` | LLM wording with placeholders → code fills facts → output guards | Final reply |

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
| Item | Design |
|---|---|
| Cognito pool | ap-south-1; no self sign-up |
| Driver sign-in | **CUSTOM_AUTH:** driver ID + booking code (`trip_codes`, 6-char, no look-alikes) → SMS OTP; password fallback. Token bound to that trip |
| Staff sign-in | Password + SMS MFA |
| Define/Create/Verify Auth Challenge Lambdas | Verify code ↔ driver ↔ ACTIVE trip (`capacity.eligibility.is_eligible`), then the OTP or password challenge; lockout counter |
| `PreTokenGeneration` Lambda | Claims: role, driver_id/trip_ids or facility_ids |
| Tokens | Access 60 min, refresh 12 h |
| SPA | PKCE; tokens in memory **[OPEN: library]** |
| Local | `scripts/issue_test_token.py` + local JWKS |

## 8. Guardrails implementation map
| Guard | Where |
|---|---|
| PII | **Presidio in the gateway Lambda container image** with custom Indian recognizers + known-name recognizer + spaCy sm (ADR-012). **Full plan in `engineering/eval-plan.md` §5:** minimisation (tools return no PII) + validated detectors (mobile, Aadhaar+Verhoeff, PAN, DL, vehicle registration, email, bank-like) + known-entity names, then typed tokens; raw text only in the DB; masked telemetry; 0-leak gate |
| Injection heuristics | `guards.flag_injection`; tool scoping is the real defence |
| Promise/fact guard | `guards.check_placeholders` |
| Safety lexicon | `safety_lexicon.yaml`, NFKC-normalised |
| Caps | Loop/turn caps in the graph config |
| Rate limits | `ratelimit.py` (Redis): 10/min, 200/day per driver; OTP 3 per 15 min |
| Kill switch | SSM parameter read on each request (cached 30 s) |

## 9. Observability and audit
- **Every log line:** JSON with `request_id`, `session_key_hash`, `role`, `route`, `latency_ms`, `tier`, `outcome`.
- **CloudWatch:** metric filters (`audit_event`, `slot_taken`, `escalation`, `login_refused`); alarms (5xx >5%, cost, escalation spike).
- **LangSmith:**
  - run metadata: scenario, lang, model, prompt_version, tier;
  - custom charts: tool calls per trace, unnecessary-scheduling rate, cost per trace, tier distribution.

## 10. Evals harness
| Item | Detail |
|---|---|
| Golden set | `evals/golden/*.yaml` (~28): must-show, ladder, 4 languages, adversarial, tiers 0–3, assisted-booking extracts |
| Code evaluators | path vs ideal; final DB state; no overlap; leak; placeholder/fact; question count; unnecessary scheduling; language; tier |
| LLM judges (`rubrics/*.md`) | clarity/brevity, empathy, refusal explanation, fluency per language |
| RAGAS faithfulness | Context = tool output / engine JSON |
| Model comparison | Same set × {Gemini Flash, Claude Haiku} → table |
| v0 → v1 | v0 = no output guards, prompt-only order; label failures; v1 = full |

## 11. Tests
| Type | Coverage |
|---|---|
| Unit | Feasibility, ranking, CP-SAT small instances, tiers, i18n script detection, PII masks |
| API | Every route, with idempotency |
| RBAC matrix | Every role × route |
| **Race** | 10/50 concurrent hold+confirm on one slot; partial overlap; self-replace; swap vs hold; expiry vs confirm; **negative control** (claims index dropped → double booking observed) |
| Login gate | Allowed, refused, revoked mid-session |
| Scenario | `scenarios/run.py` must-show 1–7 + the 9 measures |

## 12. Infrastructure (Terraform modules)
| Module | Contents |
|---|---|
| `bootstrap` | State bucket |
| `cognito` | Pool, clients, groups, Lambdas |
| `web` | S3, CloudFront (OAC, CloudFront Function SPA rewrite, response-headers CSP, `/api/*` behaviour with secret header) |
| `api` | HTTP API, JWT authorizer, Lambda (Py 3.12, Mangum) **as a container image in ECR** (Presidio + spaCy sm + langid + ETA-slip models), IAM role |
| `scheduler` | EventBridge: 5-min warm, 1-min sweep/tick |
| `observability` | Log groups (14 days), filters, alarms |
| `ssm` | Parameters |
| `budgets` | 5/10/20 USD |

Agent: `scripts/deploy_agent.sh` (zip → S3 → create/update runtime, Py 3.12).

## 13. Config files
`scoring.yaml`, `exceptions.yaml`, `rbac.yaml`, `models.yaml`, `facilities.yaml` (changeover, holds, lane), `safety_lexicon.yaml`, `i18n/*.json`

## 14. Decisions closed on 27 Nov ~19:00 (were open)
| # | Topic | Decision |
|---|---|---|
| O1 | Hold TTLs | Driver 180 s; system 10 min |
| O2 | Contention trigger | ≥2 requests for overlapping blocks within 60 s (demo) / 5 min (prod) |
| O3 | Cloud DB/cache | Neon + Upstash (local: postgres + redis containers) |
| O4 | PII | Regex only (Presidio on the roadmap) |
| O5 | SPA auth library | `oidc-client-ts` |
| O6 | Notifications | Console feed + browser notification (email P1) |
| O7 | Synthetic data | Seeded generator (seed 42): spike of 35 messages in 30 min, 3 extra long loads, Hinglish/Punjabi cases, plus ETA history for the ML model |
| O8 | Demo as-of time | Clock pinned to 4 Aug 2026 10:15 IST |
| O9 | LLM-as-judge | Claude Haiku (not the primary model) |
| O10 | Cost/ROI inputs | **The user provides the figures** (their own agent and current operations numbers to show profit). We build `scripts/roi.py` + `config/roi.yaml` (inputs: coordinator cost/hour, minutes per manual exception, exceptions/day, detention cost/hour, etc.). It combines them with **measured** token cost, latency and automation share from the scenario run and evals, and outputs pessimistic / likely / optimistic ROI, payback and cost per exception |
| O11 | Bonus ML | **Tiny ETA-slip risk model** (see §15) |
| O12 | Telegram | Dropped (roadmap) |
| O13 | Data retention | Chat 30 days; audit 1 year; logs 14 days |
| O14 | Presentation | **Live on AWS + 4-min recorded backup**; 10-slide deck; "design for all" persona sections |
| O15 | Teardown | After the grading date |

## 15. ETA-slip risk model (bonus ML)
| Item | Design |
|---|---|
| Goal | P(truck misses its planned slot start), used **only as a feature** |
| Data | Seeded synthetic history from `generator/` (no real history exists). **Labelled clearly as synthetic in the readout** |
| Features | delay_reason_code, eta_confidence, minutes between declared ETA and slot start, number of ETA updates, hour of day, distance band (origin), priority |
| Model | scikit-learn logistic regression (explainable coefficients) → `capacity/risk.py:p_miss(features)` (function, no LLM) |
| Use | (1) planning buffer += f(p_miss) (e.g. p>0.6 → +15 min); (2) proactive "slot at risk" event to the driver (P1); (3) console shows risk badges |
| Evaluation | Train/test split; AUC, calibration curve, confusion matrix at threshold; ablation (buffer with vs without the model in the replay: missed appointments and waiting) |
| Guard | The model never books or blocks. It only adjusts a buffer within [0, 30] min and flags |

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
