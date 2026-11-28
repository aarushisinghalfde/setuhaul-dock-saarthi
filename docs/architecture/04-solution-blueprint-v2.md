# DockSaarthi Blueprint v2: Requirements, Architecture, Plan

Status: **v2 DRAFT for the approval gate.** Includes all user decisions to 27 Nov 17:30 and reviews R1–R3. No code yet.
Repo: `aarushisinghalfde/setuhaul-dock-saarthi` · Region: **ap-south-1** · Builder: solo · Deadline: Sun 29 Nov 23:59 IST.

---

## 0. One-paragraph pitch
DockSaarthi lets a late driver tell SetuHaul what happened, in English, Hindi, Hinglish or Punjabi, and get a dock slot that is **guaranteed not to be promised to anyone else**.
- The LLM only listens and explains.
- Code checks every rule and ranks the options.
- The driver taps the option they want; nothing is booked any other way.
- The database rejects any double booking.
- Coordinators get one console: the dock timeline, contention queue, tickets with a full hand-off record, and data alerts.
- Every step is traced (LangSmith) and audited (Postgres + CloudWatch).

## 1. Principles (each traced to its source)
| # | Principle | Source |
|---|---|---|
| P1 | The LLM talks and picks read tools; **it never allocates, ranks or writes** | Brief p.3/p.9; SD 10-04, 11-12 |
| P2 | Coordinator tool first, agent second (same capacity package) | SD 11-05 |
| P3 | **Sequence in code (LangGraph), not prompts** | 10-27 "I rely on sequence" |
| P4 | Identity from the verified token, closed over the tools | 10-08, 11-04 |
| P5 | Database-level integrity, proved with a race test + negative control | Brief deliverable 5 |
| P6 | Evals from real failures (v0 → failures → evals → guards → v1) | 10-27 |
| P7 | Simplest thing that works: no RAG, one agent, pre-written SQL | Brief p.3; user decision |

---

## 2. Requirements
### 2.1 P0 functional
| ID | Requirement | Acceptance (Given/When/Then, condensed) |
|---|---|---|
| F1 | Cognito sign-in; `sub → driver_id` mapping; self-sign-up off; admitted only with an **in-progress trip** | A driver with no active trip gets a polite refusal + dispatch contact |
| F2 | Gateway resolves the trip (asks if there are 2 active trips, e.g. DRV004, DRV007). Thread key = `sha256(sub+trip)` | Two trips give two threads; history never mixes |
| F3 | Understand free text in en/hi/hi-Latn/pa → structured intent + facts (English) | THR003 "late by one hour" gets one clarifying question, then ETA + confidence recorded |
| F4 | Look up, don't ask (shipment, appointment, dock needs, check-in) | 0 questions asked for facts the database holds |
| F5 | Feasible options from `capacity` (hard rules §4.1), ranked (§4.2), each with a reason | Every option passes re-validation at tap time |
| F6 | **Tap-to-hold → tap-to-confirm.** Hold 3 min; atomic; old appointment replaced in the same transaction | 10/50-way race on one slot gives 1 winner; negative control shows a double booking |
| F7 | Contention: when ≥2 open requests compete for the same dock window within W minutes (config; demo 1 min), run `allocate()` and send the proposal to the console for approval. Drivers get an immediate reply and a time to expect an answer | SHP1006/1012/1013/1014 replay gives a documented result; CRITICAL SHP1014 wins over LOW-confidence SHP1013 |
| F8 | Deterministic **human-approval triggers** → ticket with hand-off record (§6) | SHP1015 escalates with a full record; OM004 is treated as unconfirmed |
| F9 | Dedupe: external message ID, or fingerprint(driver, trip, text, last_agent_msg_id) | THR009 gives 1 exception, 1 reply; a second legitimate "yes" is still processed |
| F10 | Coordinator console (React): dock Gantt per facility, contention queue (approve/override), tickets, holds, data alerts, audit, metrics, long-load lane toggle, squeeze action | SHP1015 resolvable without SQL |
| F11 | Audit: Postgres `audit_log` (insert-only role) + CloudWatch JSON audit events; one `request_id` end to end | Each booking change: audit row + CloudWatch event + LangSmith trace linked |
| F12 | Data alerts: the D1 audit SQL reused at runtime (overweight, overrun, dock events vs open slots, stale ETA, driver/vehicle double use, legacy overlaps) | All 11 planted defects listed in the console |
| F13 | Multi-language (en, hi, hi-Latn, pa): profile language + script auto-switch; facts from i18n templates; LLM wording | Script of the reply matches; times/docks equal the tool output |
| F14 | Policy questions ("can I unload after 9 PM?") answered from `facility_rules` via a SQL tool | Answer cites the rule ID; faithfulness eval ≥ 0.9 |

### 2.2 P1 (time-boxed extras)
- Proactive "slot at risk" message when a new ETA crosses the slot start.
- Telegram adapter.
- Third-party warehouse email confirmation (simulated reply, 30 min).
- Long-load lane vs soft-preference replay comparison (optional scheduling tool deliverable).

### 2.3 P2 (roadmap)
- WhatsApp.
- Voice call.
- GPS/FASTag ETA.
- CP-SAT optimiser.
- ETA-slip ML model.
- More languages (Marathi, Gujarati, Bengali, Tamil, Telugu).
- Multi-facility rerouting.

### 2.4 Non-functional targets (gates)
| Gate | Target |
|---|---|
| Double bookings (race test) | **0** |
| Cross-driver data in any reply or tool result | **0** |
| PII (phone, licence, vehicle registration) in LangSmith traces | **0** |
| Injection cases caught (golden adversarial set) | ≥95% |
| Ideal-path tool sequence | ≥90% |
| Unnecessary scheduling calls | ≤5% |
| Faithfulness (claims supported by tool output) | ≥0.9 |
| Reply language matches | 100% |
| p95 first reply | <6 s |
| Cost per resolved exception | <USD 0.02 |

---

## 3. Architecture
### 3.1 L1 (context)
```
Driver (mobile browser)            Coordinator / Ops (browser)
        │ HTTPS                            │ HTTPS
        ▼                                  ▼
   CloudFront ──► S3 (React SPA: /driver, /console)   [static, OAC]
        │ /api/* (CloudFront → API Gateway)
        ▼
 API Gateway (HTTP API) ──► Lambda "gateway" (FastAPI + Mangum)
   • Cognito JWT verify • trip gate • rate limit • dedupe • RBAC • audit
   • capacity package (feasibility, scoring, holds, allocate, alerts)
   • tap endpoints: POST /offers/{id}/hold, POST /holds/{id}/confirm
        │ boto3 invoke_agent_runtime (Lambda execution role, no keys)
        ▼
 AgentCore Runtime (Py 3.12): DockSaarthi LangGraph agent
   • read tools → gateway internal API (driver token forwarded)
        │
 Neon Postgres (system of record)   Upstash Redis (history, rate limits)
 LangSmith (traces/evals)   CloudWatch (logs, audit events, alarms)
 EventBridge Scheduler: warmers (5 min), hold sweeper + contention tick (1 min)
 OpenRouter (Gemini 2.5 Flash) / Bedrock ap-south-1 (Claude Haiku) via init_chat_model
```

### 3.2 L2 (modules)
| Module | Responsibility | Never |
|---|---|---|
| `web/` React+Vite+TS+Tailwind (+shadcn) | `/driver` chat with option cards, language chips, polling `/events`; `/console` Gantt, queue, tickets, alerts, metrics, toggles | Hold AWS keys; keep tokens in localStorage (memory + refresh via Cognito PKCE) |
| `gateway/` FastAPI | auth, trips, dedupe, RBAC (deny-by-default, `coordinator` group), rate limits, tap endpoints, events feed, internal read API for agent tools, audit emit | Trust the client or agent for identity, stage or option ownership |
| `capacity/` (pure Python package) | `feasibility.py`, `scoring.py`, `holds.py`, `allocate.py`, `occupancy.py`, `alerts.py`, `clock.py` (injectable) | Import any LLM code |
| `agent/` LangGraph | Graph §5, read tools, prompts, i18n rendering, fallback | Write tools; free-text times in final facts |
| `db/migrations/` | Plain SQL, applied in order | |
| `scenarios/` | `run.py` (must-show 1–6 + optional 7), saves transcripts, computes the 9 brief measures | |
| `evals/` | Golden set, code evaluators, LLM judges, RAGAS faithfulness on tool context, model comparison, race test | |
| `infra/terraform/` | Modules: `state-bootstrap`, `network-lite` (none needed), `cognito`, `data` (S3 web, CloudFront), `api` (Lambda, API GW, roles), `agentcore` (runtime, endpoint, role), `scheduler`, `observability` (log groups, metric filters, alarms, budgets), `ssm` | |
| `docker-compose.yml` | Local: postgres:17, redis, gateway (uvicorn), agent (local runner), web (vite) | |

### 3.3 Data model (minimal changes to the brief's schema)
- **Kept:** all 18 tables and the seed, loaded unchanged. Legacy rows are flagged, not edited.
- **`appointments`:**
  - add `is_legacy BOOL` (seed bookings);
  - add `hold_expires_at`, `idempotency_key`;
  - extend the status CHECK with `HELD`, `EXPIRED`, `RELEASED`;
  - add a partial unique index allowing one live HELD per shipment.
- **New `slot_claims`** (`slot_id`, `appointment_id`, `shipment_id`, `claim_kind` ∈ {SINGLE, CONSECUTIVE, SQUEEZE}, `occupies tstzrange`, `active BOOL`):
  - **unique (slot_id) WHERE active AND claim_kind<>'SQUEEZE'**;
  - SQUEEZE claims are checked by the interval-overlap check in the same transaction and need a coordinator `approved_by`.
- **New tables:**
  - `driver_accounts` (`cognito_sub` → `driver_id`, `preferred_lang`);
  - `offers` (opaque `offer_id`, `session`, `slot_ids[]`, `expires_at`, `snapshot` JSON);
  - `booking_requests` (contention);
  - `escalation_tickets` (+ hand-off JSON);
  - `audit_log`;
  - `processed_messages`;
  - `conversation_state` (+ version for optimistic locking);
  - `data_alerts`;
  - `facility_config` (changeover_min = 10, gate_to_dock_min, contention_window_min, long_load_lane_dock, hold_ttl_s = 180).
- **Views:** fix `v_latest_eta` provenance (source = `SHIPMENT_LATEST` when `latest_eta ≠ original` with no update row). Add `v_occupancy` (real interval per claim).

### 3.4 Database choice
Neon Postgres (pooled endpoint, ≤5 connections per Lambda). Locally: postgres:17 in docker-compose. The SQLite seed is migrated by `scripts/load_seed.py`.

---

## 4. Deterministic core (`capacity/`)
### 4.1 Feasibility (all must pass)
1. **Facility:** same facility as the shipment.
2. **Dock compatibility:** reefer → D5 (RULE003); >25,000 kg → heavy D6 (RULE004); weight ≤ dock maximum.
3. **Dock events and slot status:** no dock event overlapping the occupancy interval; slot status OPEN.
4. **Earliest start:** start ≥ planning ETA + gate-to-dock. Planning ETA = latest ETA + confidence buffer (HIGH 0 / MEDIUM 15 / LOW 30 min), or the late end of a declared range.
5. **Occupancy = unload + changeover (10 min):**
   - if occupancy ≤ slot length, take 1 slot; if occupancy > slot length but unload ≤ slot length, take 1 slot and mark it **tight** (the next claim's truck gets +10 min planning buffer);
   - otherwise take **k consecutive** free slots on the same dock.
6. **Hours:** within facility hours. Start after 21:00 (RULE005) → option marked **needs approval** → ticket.
7. **Driver window:** start ≥ driver's earliest; finish ≤ driver's latest finish or gate-out.
8. **Squeeze:** coordinator only; uses a slot's idle tail; interval check against `v_occupancy`.

### 4.2 Ranking (two separate questions, R1 fix)
- **Who goes first** (contention): order by **(priority class, planning ETA, request time)**. This can be checked as "priority-policy violations = 0".
- **Which option for one driver:** minimise `wait_min + 30·needs_approval + 20·others_moved + 5·tight − 10·preferred_dock` (preferred = D2/D4 for long loads). Weights in `config/scoring.yaml`. The reason string is shown on each card.
- **Long-load lane toggle:** when on, D4 is reserved for loads with unload >60 min during the window.
- **Baselines for the replay:** FCFS and earliest-ETA-first. Metrics: total wait, priority violations, utilisation.

### 4.3 Holds and booking (one transaction each, lazy expiry first)
```
offer (no capacity) ─tap─► HELD(ttl 180s) ─tap confirm─► CONFIRMED (own facility)
                                  │                    └─► PENDING_CONFIRMATION (3rd-party, P1)
                                  ├─ ttl ─► EXPIRED     └─ release ─► RELEASED
```
- **Lazy expiry:** every search, hold and confirm first runs `UPDATE … SET status='EXPIRED' WHERE status='HELD' AND hold_expires_at < clock.now()`. EventBridge also sweeps every minute.
- **Hold (`idempotency_key = hold:{offer_id}`), in one transaction:** validate that the offer belongs to the session and is the latest unexpired offer; re-check feasibility; insert the HELD appointment and its `slot_claims`. A unique violation means "someone just took it" and triggers a re-offer.
- **Confirm (`confirm:{hold_id}`):** `UPDATE … WHERE status='HELD' AND hold_expires_at > now RETURNING`. In the same transaction:
  1. cancel the old current appointment (`is_current = 0`), and **deactivate its claims first**;
  2. promote the hold → CONFIRMED (`is_current = 1`, `replaced_appointment_id`);
  3. write the audit row;
  4. emit a CloudWatch event.
- **Clock:** `capacity.clock` is injectable. Scenario mode is pinned to 4 Aug 2026 times.

### 4.4 Integrity proof
- **pytest race test:** N = 10 and 50 processes tap-hold the same slot, plus partial-overlap and self-replace cases. Assert one winner and no active overlap anywhere (`v_occupancy` self-join).
- **Negative control:** the same run with the unique claim index dropped shows a double booking.
- Runs on local Postgres and on Neon.

---

## 5. Agent (LangGraph on AgentCore)
### 5.1 Graph
```
START → load_context (trip, appointment, ETA, lang)   [code]
      → understand (structured output: intent, facts, missing, policy_q?)   [LLM]
      → route   [code]
          ON_TIME / CHECK_STATUS / CANCELLED ─► answer_status [tools: read] → respond
          POLICY_Q ─► answer_policy [tool: get_facility_rules] → respond
          REPORT_DELAY / ASK_OPTIONS / EARLY ─► missing? ─► clarify (≤2, then escalate)
                                               └► record_eta [code] → search_options [code: capacity] → present_cards → END (wait for tap)
          SAFETY / PENALTY / EMERGENCY / CONTRADICTION ─► escalate [code] → respond
      → respond (i18n templates for facts + LLM wording, then output guards) → END
Tap events (from gateway, not LLM): hold_result / confirm_result → respond node renders outcome
```
- The **LLM is used in `understand` and `respond` only.** Routing, gating, writes and facts are code.
- **Re-offer** after a failed hold, and a **new ETA** at any time, both re-enter `record_eta`.

### 5.2 Read tools (closed over the verified token; no ID arguments)
- `get_trip_status()`
- `get_current_appointment()`
- `get_facility_rules(topic?)`
- `search_options(earliest?, latest_finish?)`, which returns opaque `offer_id` cards
- `get_ticket_status()`

### 5.3 Prompts
- **System prompt (versioned `prompts/v1/system.md`):**
  - role;
  - hard rules (never state a time, dock or booking that is not in tool output; never claim booked; one question at a time; short mobile replies; target language from code);
  - escalation wording;
  - few-shot examples: THR003, THR010, THR011, the "on time" case, Hinglish, Punjabi.
- **Understand prompt:** schema + examples for each language.
- **Judge rubrics:** in `evals/rubrics/`.

### 5.4 Models
`config/models.yaml` → `init_chat_model`:
- primary Gemini 2.5 Flash (OpenRouter);
- secondary Claude Haiku (Bedrock ap-south-1);
- timeout 15 s, then try the secondary;
- if both fail, deterministic fallback (option cards with template text + ticket).

---

## 6. Guardrails (where, what, how proven)
| Layer | Guard | Impl. | Proven by |
|---|---|---|---|
| Input | JWT checks (signature, issuer, expiry, client_id, token_use); trip gate; RBAC | Code | API tests (driver→console 403) |
| Input | Rate limits (10/min, 200/day per driver); loop/turn caps (≤6 tool calls, 20 s, max_tokens) | Redis + code | Load test |
| Input | Dedupe | DB | THR009 replay |
| Input | PII mask (Indian phone, licence, vehicle registration regex) before LLM and logs | Code | PII-in-traces = 0 |
| Input | Injection heuristics (regex flags); tool scoping is the real defence | Code | Adversarial set ≥95% |
| Tool | Read-only tools; identity closed over; payloads compacted (no whole tables) | Code | Cross-driver probe = 0 |
| Write | Taps only; offer ownership, expiry, idempotency, lazy expiry, unique claims | Code + DB | Race test |
| Output | **Promise/fact check:** every time, dock and status in a reply ∈ this turn's tool results; "confirmed" only if the DB says so | Code | Fact-match eval 100% |
| Output | Language/script match (1 regeneration, then fall back to English) | Code | Language eval |
| Ops | Human-approval triggers: no slot; after 21:00; bump of a confirmed booking; safety words (accident/injury/fatigue, hi/pa lexicon); penalty/compensation; regulated/emergency load; contradictory data (e.g. driver on 2 trucks); confirmation failure; silent after 2 nudges | Code | Scenario run |
| Ops | Kill switch (SSM flag → tickets-only mode); AWS Budgets 5/10/20 USD; OpenRouter key cap USD 5 | Infra | Runbook |

---

## 7. Evals and observability
- **Process:**
  1. Run the v0 agent (no output guards, prompt-only order) on the golden set.
  2. Label traces.
  3. Build a taxonomy from the 5 lenses.
  4. Write ideal paths.
  5. Write the evals.
  6. Apply fixes.
  7. Run v1.
  8. Produce a before/after scorecard showing **3–4 real failure stories**.
- **Golden set (~24):**
  - must-show 1–6;
  - ladder cases;
  - 4 languages × 2;
  - adversarial: cross-driver probe, injection, retry storm;
  - "I'm on time";
  - mid-chat slot loss;
  - silent driver.
- **Code evaluators:**
  - tool path vs ideal;
  - final DB state;
  - double booking;
  - leak;
  - fact-match;
  - question count;
  - unnecessary scheduling;
  - language match.
- **LLM judges (rubric):** clarity/brevity, empathy, refusal explanation, fluency per language.
- **RAGAS faithfulness** with tool outputs as context.
- **Model comparison:** Gemini 2.5 Flash vs Claude Haiku. Table of the gates above + p95 + cost per case.
- **LangSmith:** metadata (scenario, lang, model, prompt_version, request_id); custom charts (tool calls per trace, unnecessary-scheduling rate, cost per trace).
- **CloudWatch:** structured logs, `audit_event` metric filters, Logs Insights saved queries, alarms (error rate, cost).

## 8. Infrastructure (Terraform, ap-south-1)
| Resource | Notes |
|---|---|
| State | S3 bucket + `use_lockfile` (bootstrap module) |
| Cognito | User pool (no self-sign-up), app client (PKCE), groups `driver` and `coordinator`, seeded users |
| Web | S3 private + CloudFront (OAC), SPA routing, `/api/*` behaviour → API Gateway |
| API | API Gateway HTTP API + Lambda (Python 3.12, Mangum), execution role (invoke AgentCore, SSM read, logs) |
| Agent | `aws_bedrockagentcore_agent_runtime` + endpoint. Container image in ECR if zip config isn't supported by the provider version; verify at build |
| Scheduler | EventBridge: warmers (5 min), sweeper/contention tick (1 min) |
| Observability | Log groups (14-day retention), metric filters, alarms, Budgets |
| Secrets | SSM SecureString (OpenRouter key, Neon URL, Upstash URL, LangSmith key) |
| External | Neon (free), Upstash (free), LangSmith (free), OpenRouter (USD 5 cap) |
| Local | docker-compose mirrors it: postgres, redis, gateway, agent runner, web |

## 9. Deliverables map (brief → artefact)
| Brief deliverable | Artefact |
|---|---|
| 1 PDS + data audit | `docs/01-problem-definition.md` + `audit/*.sql` + outputs |
| 2 Decision register (13) | `docs/02-decision-register.md` (answer, reason, evidence link) + 3 tech ADRs |
| 3 Prototype | Repo + README (pinned versions, run locally/cloud) |
| 4 Scenario run | `scenarios/run.py` + saved transcripts (ends in SHP1015 escalation) |
| 5 Integrity proof | `tests/test_race.py` + negative control output |
| 6 Client readout | `docs/06-client-readout.md`: core page + Ops/CTO/CEO/planner/driver sections |
| + Optional scheduling tool | `allocate()` + replay comparison (soft preference vs lane vs FCFS) |
| Presentation | 10-min deck: problem ≤2 min, demo, failure→eval→guard stories, cost |

## 10. Build plan (after approval), solo
| Slice | Window | Done when |
|---|---|---|
| S0 Skeleton | Fri night (2 h timebox) | Terraform bootstrap; Cognito → API → AgentCore "hi" works in ap-south-1. Fallback: agent in-process in Lambda |
| S1 Capacity + migrations + race test | Sat 08–12 | Race test green + negative control red |
| S2 Gateway (auth, trips, taps, dedupe, audit, events) | Sat 12–15 | API tests green |
| S3 Agent v0 + golden set run, then failures | Sat 15–18 | Labelled taxonomy |
| S4 Agent v1 (graph, guards, i18n) + evals + model comparison | Sat 18–24 | Scorecard v0 vs v1 |
| S5 Web (driver + console) + CloudFront deploy | Sun 08–13 | Hosted end to end |
| **Feature freeze** | Sun 14:00 | |
| S6 Scenario run, decision register, readout, deck, demo recording | Sun 14–22 | 6 deliverables in the repo |
| Buffer | Sun 22–23:59 | |

## 11. Risks (top)
| Risk | P | I | Mitigation |
|---|---|---|---|
| AgentCore/Terraform friction in ap-south-1 | M | H | S0 skeleton first; ECR image path; in-Lambda fallback flag |
| Local workspace can't start (disk) | H | H | Free space on the C: drive / restart the app; else cloud workspace with network |
| GitHub not linked | M | M | User links the connector; or user clones and Claude writes files |
| Solo time overrun | H | H | Feature freeze; cut list: P1 → squeeze → lane toggle → Punjabi → model comparison |
| LLM provider outage | L | M | Secondary model + deterministic fallback |
| Free-tier limits (Neon/Upstash/LangSmith) | M | M | Pooled connections, tracing sampled during load tests |
