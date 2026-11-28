# Solution Blueprint v1: Requirements, Architecture and Plan (Phases 2–3)

Status: **DRAFT v1, going to multi-agent review.** No code yet.
Working names: agent **"DockSaarthi"**, repo **`docksaarthi`** (to be confirmed, see §11).
Inputs: discovery report (`docs/discovery/01-discovery-report.md`), course notes A–E (`docs/course-notes/`), brief, data package.

---

## 0. Design principles (each traced to a course source)
1. **The LLM does two jobs only: talk to the driver and decide which tool to call next.** Feasibility, ranking, holds and commits are code (SD 10-04, 11-12: "AI picking the slot → negative marks").
2. **Coordinator tool first, agent second** (SD 11-05). The capacity service and the coordinator console work without any LLM, and the agent is a client of the same API.
3. **Order is enforced in code, not trusted to the prompt** ("I never rely on prompts, I rely on sequence", 10-27). A conversation state machine opens up each tool only at the right stage.
4. **Identity comes from the token, never from the model** (10-08, 11-04). Tools are built per request, with the verified driver and trip held inside them; no tool takes a `driver_id` argument.
5. **The database guarantees correctness.** No-overlap is a database constraint, not a check that two requests can race past.
6. **Evals start from real failures** (10-27). A naive v0 agent is run first to collect real failures, then each one goes failure → eval → guardrail.
7. **Simplest thing that works.** One agent, no RAG, no multi-agent runtime (brief p.3; RAG section in ADR-07).

---

## 1. Requirements (Phase 2)

### 1.1 Functional, P0 (pilot must-have)
| ID | Requirement | Acceptance (Given/When/Then, short form) |
|---|---|---|
| F1 | Driver sign-in (Cognito) admitted **only with an in-progress trip** | Given a driver with no active trip, when they sign in, then chat is refused politely with dispatch contact |
| F2 | Trip-scoped conversation (session = driver `sub` + trip) | Given 2 trips, then 2 separate threads; history never mixes |
| F3 | Capture delay/ETA from free text; ask ≤2 clarifying questions for facts the backend can't know | THR003 "late by one hour" → 1 question → ETA recorded with confidence |
| F4 | Look up, don't ask: shipment, current appointment, dock needs, check-in state | No question asked for any fact the database holds (eval M-ASK) |
| F5 | Feasible options from the **Capacity Service** (hard rules) ranked by a transparent score | Every option passes re-validation; the reason is shown |
| F6 | Hold → confirm with an atomic commit; old appointment replaced in the same transaction | 10 parallel holds on one interval → exactly 1 succeeds |
| F7 | Batch allocation when there's contention (window configurable: 5 min in production, 60 s in the demo) | Replay of SHP1006/1012/1013/1014 gives a documented, reproducible result |
| F8 | Escalation tickets with a complete hand-off record (no slot, silent driver after 2 nudges, after-21:00 start, bumping a confirmed booking, data conflict, failed confirmation) | SHP1015 → ticket with ETA, constraints, options tried, reason |
| F9 | Dedupe: the same external message, or same driver + trip + same text within 2 min, is processed once | THR009 replay → one exception, one reply |
| F10 | Coordinator console: dock timeline (Gantt), request queue, batch proposal approve/override, tickets, holds, audit log | A coordinator can resolve SHP1015 from the console without SQL |
| F11 | Audit trail: append-only log of every state change (who/what/when/why, trace ID) | Every booking change has an audit row linked to its LangSmith trace |
| F12 | Data-defect guards: overweight dock, unload longer than window, dock events, stale ETA, driver/vehicle double assignment flagged at runtime | Each planted defect is detected and shown in the console "Data alerts" |

### 1.2 P1 (extras, time-boxed)
- Hindi/Hinglish replies (script/regex detection, no LLM call for detection).
- Telegram channel adapter.
- Third-party warehouse confirmation by email (simulated reply, 30-minute expiry).
- Proactive "your slot is at risk" message when an ETA update crosses the slot start.
- Two-model comparison report.
- Real Cognito OTP or email verification.

### 1.3 P2 (roadmap only)
- WhatsApp (Twilio sandbox).
- Voice-call confirmation.
- GPS/FASTag ETA.
- CP-SAT optimiser.
- ETA-slip ML model.
- Policy RAG.
- Multi-facility rerouting.

### 1.4 Non-functional
- **Performance:** p95 time to first reply under 6 s; p95 option search under 300 ms.
- **Correctness:** **0** overlapping active bookings, enforced by the database.
- **Security:** no cross-driver data; no secrets in the zip or repo; least-privilege IAM.
- **Cost:** under USD 0.02 per resolved exception in model cost; infrastructure on free or low tiers.
- **Observability:** 100% of traces in LangSmith; request ID and user ID on every log line.
- **Scale target:** 6 facilities, 32 docks, 35 messages in 30 minutes. Test with Locust.

---

## 2. Architecture options (Phase 3) and the choice

| | **Option A: Thin agent on AgentCore + capacity API (recommended)** | Option B: All-in-one backend (agent loop inside FastAPI) | Option C: Event-driven (queue + workers + LangGraph) |
|---|---|---|---|
| Agent hosting | AgentCore runtime (taught, graded) | Same process as the API | Workers |
| Correctness | Capacity API + Postgres constraint | Same | Same, plus queue ordering |
| Effort by Sunday | Medium | Low | High (LangGraph not taught yet) |
| Course alignment | Highest (kiosk pattern) | Misses AgentCore | Ahead of the syllabus |
| Risk | AgentCore config (Python 3.12, env vars) | Weaker "deployment" story | Too much for 2.5 days |

**Choice: A.** B is the fallback if the AgentCore deploy blocks for more than 2 hours, because the agent code is identical and only `runtime.py` changes.

---

## 3. Architecture

### 3.1 L1 (context)
```
 Driver (mobile web / Telegram*)          Coordinator / Ops lead (web console)
            │  HTTPS + Cognito JWT                    │ HTTPS + Cognito JWT (group=coordinator)
            ▼                                          ▼
 ┌───────────────────────── Web app (React, Vercel/Amplify) ──────────────────────────┐
 └───────────────────────────────────────┬─────────────────────────────────────────────┘
                                         ▼
                     ┌──────── Gateway API (FastAPI) ────────┐
                     │ auth • trip gate • rate limit • dedupe │──────► Capacity Service (same API, /capacity/*)
                     │ idempotency • audit • metrics          │              │
                     └──────────────┬─────────────────────────┘              ▼
                                    │ boto3 invoke (IAM user)        Postgres (Neon): ops data,
                                    ▼                                 holds, tickets, audit
                  AgentCore Runtime: DockSaarthi agent ──tools──► Capacity API (driver-scoped token)
                  (LangChain tool loop, OpenRouter LLM)
                                    │
                         Redis (Upstash): chat history       LangSmith: traces, evals, dashboards
```
*P1.

### 3.2 L2 (components and responsibilities)
| Component | Responsibility | Must NOT |
|---|---|---|
| `web/driver` | Chat UI, tap-to-choose option cards, language toggle, mobile-first | Hold AWS keys |
| `web/console` | Dock Gantt, queue, batch approve/override, tickets, data alerts, metrics | Write to the DB directly |
| `gateway/auth.py` | Verify Cognito JWT (signature, issuer, expiry, client_id, token_use); roles from groups | Trust any client-sent IDs |
| `gateway/trips.py` | Trip gate: active trip required; resolve `trip_id`; session ID = `sha256(sub+trip)` (≥33 chars) | |
| `gateway/dedupe.py` | Message fingerprint + idempotency keys | |
| `gateway/chat.py` | Invoke AgentCore with session ID plus a signed short-lived **driver-scope token** | |
| `capacity/feasibility.py` | Hard rules (§4.1); returns options with reasons | Use an LLM |
| `capacity/scoring.py` | Transparent weighted score (§4.2) | |
| `capacity/batch.py` | Contention window, greedy allocation by priority, then FCFS baseline comparison | |
| `capacity/holds.py` | State machine (§4.3), transactions, expiry sweeper | |
| `capacity/escalation.py` | Ticket rules and hand-off record | |
| `agent/agent.py` | LangChain tool loop; stage-gated tools; system prompt | Choose slots or invent availability |
| `agent/tools.py` | `make_tools(scope_token)`: closures over the verified driver and trip | Accept `driver_id` / `shipment_id` from the model |
| `agent/runtime.py` | AgentCore entry (`/invocations`, `/ping`) | Contain secrets |
| `evals/` | Golden set, deterministic evaluators, LLM judges, model comparison, Locust, concurrency test | |

### 3.3 Data model additions (minimal schema change, per mentor)
- `appointments`: add `hold_expires_at`, `idempotency_key`, `occupies tstzrange`. Add statuses `HELD`, `REQUESTED`, `EXPIRED`, `RELEASED`.
- **Postgres exclusion constraint:** `EXCLUDE USING gist (dock_id WITH =, occupies WITH &&) WHERE (status IN ('HELD','REQUESTED','PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS'))`. This is the integrity proof: overlap is impossible even with 50 concurrent writers.
- New tables:
  - `booking_requests` (batch queue);
  - `escalation_tickets`;
  - `audit_log` (append-only);
  - `processed_messages` (dedupe);
  - `conversation_state` (stage, slots offered, version);
  - `data_alerts`;
  - `facility_config` (gate-to-dock buffer, changeover, contention window).
- The seed is loaded from the SQLite package unchanged. **Data defects are kept, not cleaned.** Guards detect them (F12).

---

## 4. Deterministic core

### 4.1 Feasibility (all must pass)
1. Same facility as the shipment destination.
2. Dock type compatible:
   - reefer load → reefer dock;
   - load over 25,000 kg (RULE004) → heavy dock;
   - load weight ≤ the dock's maximum.
3. No dock event (breakdown or maintenance) overlapping the occupancy interval; slot not BLOCKED or CLOSED.
4. Start ≥ planning ETA + gate-to-dock buffer, where planning ETA = latest ETA plus a buffer by confidence: HIGH +0, MEDIUM +15, LOW +30 minutes, or the late end of a declared range.
5. Occupancy = [start, start + unload minutes + changeover] doesn't overlap active bookings on the dock.
6. Within facility hours. A start after RULE005 (21:00) is allowed only as **"needs approval"**, which creates a ticket.
7. Inside the driver's window: earliest acceptable start, and latest finish or gate-out from F3.

### 4.2 Score (shown to the coordinator, explainable)
`score = 100·priority_w + 30·commitment − 1·wait_min − 20·moves_others − 50·after_hours`
- Priority weights: CRITICAL 1.0, HIGH 0.7, NORMAL 0.4, LOW 0.1.
- `commitment` = 1 if the truck already holds a confirmed booking that day.

Weights live in `config/scoring.yaml`. The mentor suggested rules in YAML.

**Batch:** sort requests by (priority desc, planning ETA asc, request time asc), then assign each the best-scoring feasible interval. Trucks already unloading are fixed. A bump of a confirmed booking is only **proposed** and goes to the coordinator.

**Baseline comparison:** FCFS and earliest-ETA-first on the same snapshot, measured by total wait, priority violations and utilisation.

### 4.3 Hold and booking state machine
```
OFFERED(no capacity) ──pick──► HELD (expires 3 min) ──driver "yes"──► CONFIRMED (SetuHaul-owned facility)
                                     │                         └──► REQUESTED (third-party, 30 min) ─► CONFIRMED / REJECTED / EXPIRED
                                     ├─ timeout ─► EXPIRED   └─ driver changes mind ─► RELEASED
```
- **On CONFIRMED,** in one transaction: re-check feasibility, insert the new row, mark the old appointment `is_current=0` and `CANCELLED (replaced)`, set `replaced_appointment_id`, write an audit row.
- **Idempotency:** each write tool call carries `idempotency_key = hash(session, stage_version, slot)`. A retry returns the original result.
- **Re-offer:** if a hold fails (someone else won), the agent says so plainly and offers the next best options. This is ladder level 5.

---

## 5. Agent design

### 5.1 Conversation stages (enforced in code; tools opened per stage)
`IDENTIFY_TRIP → UNDERSTAND (intent + facts) → CLARIFY (≤2) → OFFER → HOLD → CONFIRM → DONE | ESCALATED`

| Stage | Allowed tools |
|---|---|
| IDENTIFY_TRIP | `get_my_trips` |
| UNDERSTAND | `get_trip_status`, `get_facility_rules` |
| CLARIFY | (none) |
| OFFER | `record_eta_update`, `find_slot_options` |
| HOLD | `hold_slot` (only for an option ID shown this session) |
| CONFIRM | `confirm_booking` (only after the driver's explicit yes, detected deterministically plus by the model), `release_hold` |
| Any stage | `escalate_to_coordinator` |

The **next-best-action** step comes first on every turn: structured output `{intent, facts_found, missing, next_action}` where intent is one of REPORT_DELAY / ASK_OPTIONS / CHECK_STATUS / ON_TIME / EARLY / CANCEL / OTHER. ON_TIME and CHECK_STATUS never open the scheduling tools. This is the fix for the bug discussed in the 24 Nov class.

### 5.2 Tools (8, docstrings: what / when / when not)
- `get_my_trips()`
- `get_trip_status()`
- `get_facility_rules()`
- `record_eta_update(eta, confidence, range_end?, reason)`
- `find_slot_options(earliest?, latest_finish?)`
- `hold_slot(option_id)`
- `confirm_booking(hold_id)`
- `release_hold(hold_id)`
- `escalate_to_coordinator(reason, summary)`

All call the Capacity API with the driver-scope token, Pydantic-validated, and return compact cards, never whole tables.

### 5.3 System prompt (outline, written in Phase 5 and versioned)
1. Role: DockSaarthi, SetuHaul's dock-rescheduling assistant for drivers.
2. Hard rules:
   - never state that a slot is booked unless `confirm_booking` returned CONFIRMED;
   - never invent times;
   - ask only for missing facts;
   - one question at a time;
   - reply in the driver's language (passed in by code);
   - short messages for mobile.
3. Explain refusals with a reason and the next step.
4. Escalation wording plus what happens next.
5. Few-shot examples: THR003, THR010, THR011, the "on time" case.

### 5.4 Model
OpenRouter (as in class): **Gemini 2.5 Flash** as primary, **GPT-4o-mini** as the challenger. They are compared on the same eval set for quality, tool accuracy, p95 latency and cost per resolved case (ADR-06).

---

## 6. Guardrails matrix
| Layer | Guard | Type | Failure → |
|---|---|---|---|
| Input | Cognito JWT checks; trip gate; rate limit (per driver: 10 messages/min) | Code | 401 / polite refusal |
| Input | Dedupe (external ID or fingerprint) | Code | Return the previous reply |
| Input | Prompt-injection and off-topic heuristics; maximum length | Code + LLM classifier on flag | Refuse, log |
| Input | PII redaction before logs and LLM (phone, licence, vehicle registration) via regex + Presidio | Code | Masked |
| Tool | Stage gating; Pydantic arguments; option IDs must come from this session's offers | Code | Tool error returned to the model |
| Tool | Driver-scope token; API authorisation | Code | 403 |
| Tool | Idempotency keys; exclusion constraint; feasibility re-check at confirm | Code / database | Conflict → re-offer |
| Output | **Promise check:** a reply saying confirmed/booked must match the database state | Code | Rewrite or block |
| Output | Language matches what was detected; no other shipment IDs present | Code | Regenerate |
| Ops | Escalation rules (F8); after-hours approval; kill switch (agent off → tickets only) | Code | Ticket |

---

## 7. Evaluation and observability (LangSmith)
- **Tracing:** root run per chat turn; child runs for stage decision, LLM calls and tool calls; metadata on each run: `driver_sub_hash`, `trip`, `scenario_id`, `model`, `prompt_version`.
- **Process:**
  1. **v0 run** of the naive agent (no stage gating, no promise check) over the golden set.
  2. Hand-label traces as acceptable / not / insufficient evidence.
  3. Group failures by the 5 lenses.
  4. Write the ideal paths.
  5. Derive the evals.
  6. Fix.
  7. Run **v1** and show the before/after scorecard. This produces the "3–4 real failures journey" for the presentation.
- **Golden set:** about 40 scripted conversations:
  - every ladder case;
  - invented cases (Hinglish, "on time", cross-driver probe, injection, retry storm, mid-chat slot loss, silent driver);
  - each with expected tools, final database state and must-not lists.
- **Evaluators:**
  - deterministic: tool sequence vs ideal path; final state; double booking; cross-driver leak; promise consistency; question count; unnecessary scheduling call;
  - LLM judge with a rubric: clarity, empathy and brevity, correct language, explanation of refusals.

  Online on 100% of demo traces; offline on the golden set.
- **Integrity proof:**
  - pytest + multiprocessing with 10, then 50 concurrent holds per interval → asserts 1 winner and no overlaps across the whole database;
  - Locust spike of 35 drivers in 30 minutes, compressed.
- **Dashboard metrics:**
  - LangSmith custom charts: tool calls per trace, tool calls per LLM call, p95, cost per trace;
  - console metrics tab: M1–M13 from the database.

---

## 8. Infrastructure and cost (to confirm with you)
| Piece | Choice | Cost |
|---|---|---|
| Agent | AgentCore runtime, Python 3.12, zip via S3, env vars in AgentCore config | Pay per use (small); delete after demo |
| Auth | Cognito (driver + coordinator groups) | Free tier |
| Gateway + Capacity API | FastAPI on AWS App Runner **or** Render/Railway free | About USD 0–5 |
| DB | Neon Postgres (free) | 0 |
| History | Upstash Redis (free) | 0 |
| Web | React (Vite) + Tailwind + shadcn on Vercel | 0 |
| Secrets | AgentCore env + SSM Parameter Store; `.env` local only | 0 |
| LLM | OpenRouter, about USD 2–5 for all evals | Low |
| Observability | LangSmith free tier | 0 |

---

## 9. ADR list (to be written in full)
| ADR | Decision |
|---|---|
| 01 | Deterministic capacity service; LLM never allocates |
| 02 | Postgres exclusion constraint for no-overlap (vs app locks / SQLite) |
| 03 | Short hold on pick (vs hold-all-shown / no hold) |
| 04 | Contention window + greedy priority allocation (vs FCFS / CP-SAT) |
| 05 | One agent + code-enforced stages (vs multi-agent / LangGraph) |
| 06 | Model choice by eval comparison |
| 07 | No RAG (all facts are structured); policy RAG deferred |
| 08 | Session = sub + trip; tools closed over identity |
| 09 | Two warehouse types: own facility auto-confirms; third-party via email |
| 10 | Keep data defects; detect at runtime |

---

## 10. Build plan (after approval), with LOOP files
**LOOP files** (`docs/loops/`):
- one per workflow: `delay-report`, `ask-only`, `early-arrival`, `contention-batch`, `no-slot-escalation`, `cancelled-shipment`, `retry-dedupe`;
- each lists: trigger, ideal path, stages, tools, database writes, guards, evals, done-when;
- plus `BUILD-LOOP.md`, the per-slice dev loop: re-read spec → test first → implement → run tests and evals → review diff → update docs.

| Slice | When | Done when |
|---|---|---|
| S1 Capacity core + Postgres + integrity test | Sat AM | 50-way race → 1 winner; feasibility unit tests green |
| S2 Gateway API + auth + dedupe + audit | Sat midday | JWT checks + trip gate tests green |
| S3 Coordinator console (Gantt, queue, tickets) | Sat PM | SHP1015 resolvable in the UI |
| S4 Agent v0 → golden-set run → failures | Sat PM | Labelled failure taxonomy |
| S5 Agent v1 (stages, guards) + evals + model comparison | Sat night | Scorecard v0 vs v1 |
| S6 Driver web app + AgentCore deploy | Sun AM | End-to-end on hosted URLs |
| S7 P1 extras (Hindi, Telegram, proactive) | Sun midday | Time-boxed |
| S8 Docs: PDS, decision register, client readout, deck, demo recording | Sun PM | Six deliverables in the repo |

---

## 11. Naming (your pick)
| Agent name | Meaning | Repo |
|---|---|---|
| **DockSaarthi** | *Saarthi* = charioteer/guide; guides drivers to a dock | `docksaarthi` |
| **SlotSetu** | *Setu* = bridge (echoes SetuHaul); bridges a late truck to a free slot | `slotsetu` |
| **Raahi** | "traveller's companion" | `raahi-dock-agent` |
| **BaySaathi** | *Saathi* = companion; bay = dock | `baysaathi` |

## 12. Assumptions made where you didn't answer
- **RAG:** none at runtime (ADR-07); explained in the readout.
- **Model:** OpenRouter with a 2-model comparison.
- **Hold model:** short hold on pick.
- **Database:** Neon Postgres.
- **Allocation:** contention window + score.
- **Framework:** class LangChain tool loop on AgentCore instead of Strands, because Strands was never taught and the kiosk repo is LangChain. **Needs your confirmation.**
