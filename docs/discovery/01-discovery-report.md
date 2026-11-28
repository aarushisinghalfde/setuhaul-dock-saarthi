# SetuHaul Driver-Exception Service: Discovery Report (Phase 0 + Phase 1)

Status: **DRAFT for approval.** No code has been written. · As of: Fri 27 Nov 2026, 13:45 IST · Deadline: **Sun 29 Nov 2026, 23:59 IST** (Mini Project 2)

---

## 0. Sources read

| Source | Read? | Key takeaway |
|---|---|---|
| Project brief (10 pp) | Full | Six things to hand in; decisions 1–13; "agent never decides alone" boundaries |
| Data package (SQLite, 18 tables, 4 views, guide, dictionary) | Full; every table queried | Snapshot of 4 Aug 2026 with planted data defects (see §1.6) |
| Session 6 whiteboard | Full | 7 hardening layers; app.py → api.py → history/agent → tools → DB; Cognito + AgentCore flow |
| 12 Nov Mini Project 2 Q&A (transcript) | Project part read in full; career chatter skimmed | Grading signals (see §1.9) |
| 24 Nov doubt-clearing (transcript) | Full | Next-best-action, deterministic scheduler, 5-min batching, trip-gated auth, two warehouse types |
| Post-reads: AgentCore 2, Basic Agentic Loop, MP2 "Check yourself", Evals & Guardrails, LangSmith Monitoring, Observability pre-read, Prove It Works, L1 Architecture | First 1–3 pages of each (the viewer loads pages lazily) | Patterns and vocabulary to reuse (see §1.9) |
| Session recordings (external links), M1/M2, Azure sessions, Tool-calling/Memory zips | **Not read** | Can fetch on request |

## Phase 0: Environment assessment

| Item | Finding |
|---|---|
| Project type | **Greenfield.** There's no repo yet, only the data package. |
| Reusable code | **Kiosk reference repo** `github.com/sameerzz/kiosk-agent-core`, the class pattern: Cognito → `gradio_app.py` → `api.py` (sessions/history in Redis) → `agent.py` → `tools.py` (closures carry the verified `sub`) → `database.py`. Reusing it saves the most time and matches what is graded. |
| This cloud workspace | Python 3.13, Node 22, git, docker. **Package installs are blocked** (network off): no boto3, Strands, AgentCore SDK, LangSmith, OR-Tools. It can write docs and run pure-Python logic and tests only. |
| AgentCore runtime constraint | The post-read lists **Python 3.13 instead of 3.12** as a known deploy failure, so pin **3.12**. The zip limit is 250 MB. Inbound auth is IAM (backend) plus Cognito JWT (customer). |
| AWS | Your class Cognito pool exists (eu-north-1, `kiosk-user-pool`). Credentials, region choice and budget are **unknown**. |
| Unknowns | Where the code will be built and run (your laptop or this workspace with network on); LLM provider (class used OpenRouter); LangSmith key; solo or group. |

**Critical unknown:** the build has to happen somewhere that can install packages and reach AWS. That is either your computer (connect a folder in the desktop app so I can work there) or this workspace with network access turned on.

---

## Phase 1: Problem definition

### 1.1 Problem statement
- **What:** when a truck runs late (traffic, a breakdown, loading delay), its dock appointment breaks. Drivers report delays by chat in messy language ("late by one hour", "anything after 7"). Someone has to find a feasible new slot across limited, rule-bound dock capacity while other drivers want the same slots.
- **Who feels it:** drivers (waiting, missed next pickups), warehouse planners (idle docks or overbooked docks), coordinators (5 per shift against 20–35 messages in a 30-minute spike), and consignees (stock arrives late).
- **How it's handled today:** coordinators read chats, check several systems (transport plan, dock scheduler, gate check-in, email), and book by hand.
- **Why that fails:** too slow in spikes, and two people can promise the same slot. The snapshot already shows this: competing pending bookings, bookings left confirmed for trucks that can't make them, a confirmation email that failed silently, and overweight dock assignments.
- **Evidence:** the snapshot (proved with queries in §1.6) and the operating profile in the brief (280–360 loads a day, 190–240 appointments, 32 docks, no GPS). The ATRI detention figures are US context only, not SetuHaul data.

### 1.2 Personas and stakeholders
| Role | Who (from data) | Needs | Can block adoption? |
|---|---|---|---|
| **Primary: driver on an active trip** | e.g. Pradeep Jat, DRV014 (critical hospital consumables, ETA 11:25) | Fast, clear options; a promise that holds; no repeated questions | Yes. Drivers ignore or game the system if it's slow or unfair ("drivers will exploit"). |
| Warehouse coordinator | Neha Bansal (Jaipur) | Feasible arrivals; no overbooking; control over exceptions | **Yes.** Loses control if the bot books blindly. |
| Shift manager | Anita Joshi | Escalations with full context; late-start approvals | Yes |
| SetuHaul ops coordinators (5 per shift) | n/a | One consistent queue; fewer manual cases | Yes |
| Dispatcher / carrier | 4 carriers | Revised plan; status of their trucks | Partly |
| Consignee | e.g. CareSupply Rajasthan | Reliable revised arrival | No, but cares about the outcome |
| Admin / ops lead | (you, in the demo) | Dashboard, audit trail, metrics | n/a |

### 1.3 User journey
**Today:** driver texts → coordinator reads → checks the transport plan, dock sheet and gate log → phones or emails the warehouse → replies to the driver. It takes minutes to hours, slots get double-promised, and there's no record.

**Proposed:**
1. Driver logs in. **Only drivers with an in-progress trip are admitted.**
2. The chat is keyed on session ID plus trip ID.
3. The agent decides the next best action. It asks only for what the system can't know, and looks up everything else.
4. The deterministic capacity service returns feasible options.
5. The driver picks one. An atomic hold is taken, then confirmed.
6. The driver gets a plain confirmation. When no safe automatic outcome exists, a ticket goes to a human with a complete hand-off record.
7. Every step is traced in LangSmith and written to an audit table.

### 1.4 Value proposition
Fewer coordinator touches per exception, zero conflicting promises, less driver waiting, better use of scarce docks, and an audit trail for every decision.

### 1.5 Success metrics (defined before building)
Each metric gets a metric card (numerator, denominator, source, window). Baselines are not invented: they are collected from the scripted scenario set, a "before" run without guardrails versus the final system.

| # | Metric (from the brief's measures and course lenses) | Formula | Target | Lens |
|---|---|---|---|---|
| M1 | Conflicting or duplicate allocations | active bookings overlapping in time on one dock, ÷ booking attempts | **0** (integrity test) | Outcome |
| M2 | Options later found infeasible | options failing re-check at confirm ÷ options confirmed | 0 shown-as-confirmed; failures handled gracefully | Decision |
| M3 | Unnecessary scheduling-tool calls | scheduling calls when the intent didn't need one ÷ conversations | ≤ 5% (LLM judge plus code) | Trajectory |
| M4 | Correct tool sequence vs ideal path | traces matching the ideal path ÷ traces | ≥ 90% | Trajectory |
| M5 | Cross-driver data access | tool calls returning another driver's data | **0** | Guardrail |
| M6 | No-slot escalations handled | escalations with a complete hand-off record ÷ no-slot cases | 100% | Outcome |
| M7 | Driver clarification turns | questions asked ÷ resolved case | ≤ 2 median | Input |
| M8 | Share resolved without manual takeover | auto-resolved ÷ all exceptions | measure; no target until a baseline exists | Outcome |
| M9 | Time from first message to usable outcome | p50 / p95, in seconds and turns | p95 < 60 s in the scripted run | Ops |
| M10 | Priority-policy violations | decisions contradicting the stated policy | 0 | Decision |
| M11 | Average driver waiting after rescheduling; slot utilisation | from scenario replay | report, compare against a simple dispatch baseline | Outcome |
| M12 | Cost per resolved exception; p95 latency; error rate | LangSmith | report | Ops |
| M13 | Reply-quality rubric (accuracy against database state, no over-promising, clarity) | LLM-as-judge, 1–10 per criterion | ≥ 8 | Outcome |

### 1.6 Data reality (evidence, each one proved with a query)
1. **Overweight bookings:** SHP1014 (21,000 kg) on D1 (max 20,000); SHP1005 (20,500 kg) on D3 (max 20,000).
2. **Unloads longer than their slot:** 7 active bookings need 60–75 minutes in 60-minute slots, so the overrun spills into the next slot.
3. **Bookings still held that can't be met:** SHP1006, SHP1015 and SHP1017 have ETAs after their slot start but are still marked confirmed.
4. **Dock events not reflected in slots:** D3's 09:00 slot stays open after the 09:15 breakdown; the availability view ignores dock events.
5. **Same driver or truck in two places:** DRV007 is driving two trucks at once; DRV001/VEH001 and VEH015 have overlapping trips.
6. **Mislabelled ETA source:** for 4 shipments the view reports the original plan with HIGH confidence although the latest ETA has changed.
7. **No single "now"** across tables: rows run from about 10:15 to 16:30. **Assumption: the as-of time is set per scenario.**
8. **Silent confirmation failures:** OM004 failed (to an address not in contacts); OM002 is still queued.
9. **Dedupe key not enforced:** EXC001 and EXC009 share a key; a messaging retry opened a second thread.
10. **Four live shipments have no booking.**

**What the 2 unique indexes don't cover:** time overlap, compatibility and weight, dock events, hold expiry, stale ETAs, driver/vehicle conflicts, dedupe.
**Approach (per Sameer):** don't spend time cleaning the data. Build guards that **detect and handle** these defects at runtime, and present 2–3 of them as "found → guarded".

### 1.7 Assumption register
| # | Assumption | Importance | Confidence | How to validate | If wrong |
|---|---|---|---|---|---|
| A1 | 5 coordinators are always available | Med | Confirmed by mentor | — | Escalation SLA changes |
| A2 | Jaipur DC is SetuHaul-owned (auto-book); a third-party site needs email confirmation with a 30-minute expiry | High | Mentor suggestion | Your choice | Pending-confirmation flow changes |
| A3 | Gate to dock is 10 minutes (config per facility) | Low | Low | Config value | Buffer math shifts |
| A4 | Slot length is fixed at 60/90 minutes, but feasibility uses the real unload duration plus a 10-minute changeover | High | Med | Scenario replay | Overbooking spills |
| A5 | Vague ETA: ask once; if still a range, plan on the late end plus a buffer based on confidence | High | Med | Scenario M7 | Missed slots or wasted capacity |
| A6 | Driver silent: 2 nudges (10 minutes normally, 5 in a spike), then a ticket | Med | Mentor | — | Stuck threads |
| A7 | No live GPS (the brief); a GPS/FASTag ETA is a P2 idea | Med | High | — | — |
| A8 | Scale: design for 6 facilities, 32 docks and 35 messages per 30 minutes; test on the snapshot plus synthetic spikes | Med | High | Load test | — |
| A9 | Adding synthetic data is allowed; keep the schema changes minimal | Med | Mentor | — | — |

### 1.8 Edge cases and intended answers
| Case | Seed | Intended behaviour |
|---|---|---|
| Ask-only (no booking) | THR011 | Show options, hold nothing, say clearly that nothing is booked |
| Missing facts | THR003, THR010 | Ask one targeted question; for THR010 the backend narrows it (DRV004 is already in the yard with SHP1004, so SHP1020 is likely) |
| "I'm on time" | (mentor's bug) | Next-best-action = acknowledge, no tool call |
| Rules narrow the options | SHP1010/1015/1016 | Reefer only D5; >25,000 kg only D6; dock events applied |
| Several trucks, few slots | SHP1006/1012/1013/1014 | 5-minute batch, scored; CRITICAL can win; a pending low-confidence hold can lose |
| The world changes mid-chat | APT1008, THR009 | Re-check at confirm; the option vanished, so re-offer; deduplicate retried messages |
| No feasible slot | SHP1015 | Escalate with a hand-off record; never invent a slot |
| Early truck | SHP1003 | Gets an earlier free slot only if no scheduled or higher-priority work is displaced |
| Cancelled shipment | THR012 | Refuse politely; point to dispatch |
| Cross-driver probe / prompt injection | synthetic | Tools are scoped to the verified driver plus trip, so another driver's data is unreachable |
| Late start after 21:00 | RULE005 | Needs human approval |
| Confirmation failure | OM004 | Treat as unconfirmed; escalate |

### 1.9 What the course expects (grading signals)
- **Solution weighs more than problem.** Show the problem in about 2 minutes of a roughly 10-minute presentation.
- **Must show:**
  - authentication and authorization (no cross-customer leaks);
  - idempotency;
  - the right tool at the right time;
  - **3–4 real failures** → observed in LangSmith → turned into an eval → turned into a guardrail, shown as a journey;
  - eval rubrics with the reasoning behind them;
  - an HLD with L1 and L2 diagrams;
  - **a custom dashboard**.
- **Scheduling must be deterministic** (rules, a heuristic or a solver). Letting the LLM pick slots gets "negative marks". A tiny ML model (for example, ETA-slip risk) is a bonus.
- **Course vocabulary to reuse:**
  - five lenses (input / trajectory / decision / dependency / outcome);
  - the ideal path per scenario;
  - judge vs code checks, online vs offline;
  - metric cards;
  - IAM for the backend and Cognito for the driver;
  - the 7 hardening layers;
  - cost per resolved case;
  - a forced sequence (checkpoints in code) over prompt-only rules.

### 1.10 Where I'm pushing back on the checklist
1. **RAG / RAGAS (faithfulness, recall, precision, MRR):** nothing in this problem needs retrieval. All facts are structured database rows; the brief says capacity is a structured decision. RAG hasn't been taught yet either. Adding it costs time and invents a problem. **Option:** a small, clearly justified "policy & SOP Q&A" retrieval (facility rules, driver FAQs) evaluated with RAGAS. That's the only honest place it fits. I'll ask you to decide.
2. **"Multiple agents":** at runtime, use **one** conversation agent plus deterministic services (simplest thing that works, as the brief says). Multiple agents belong in **our design process**: an architect, critical reviewers and a CTO reviewing the plan at the Phase 4 gate.
3. **Evals:** LangSmith (taught) over RAGAS; RAGAS only if RAG is approved.

### 1.11 Draft scope (to be confirmed in Phase 2)
- **P0 (must work):**
  - trip-gated login;
  - agent with next-best-action and fixed-SQL tools;
  - capacity service (feasibility check + hold → confirm + atomic commit);
  - 5-minute batch scheduler with a transparent score;
  - escalation tickets plus hand-off record;
  - audit table;
  - integrity test;
  - LangSmith traces and evals;
  - ops dashboard;
  - scenario run across ladder levels 1–6;
  - deployment on AgentCore.
- **P1 (extras):** Telegram channel; Hindi/Hinglish replies; WhatsApp via the Twilio sandbox; real Cognito OTP; third-party warehouse email confirmation (simulated reply); ETA-slip risk model.
- **P2 (future):** voice-call confirmation; GPS/FASTag ETA; CP-SAT optimisation; multi-facility rerouting.

### 1.12 Validation plan
Replay each seeded case and a synthetic spike (35 messages in 30 minutes, 10 drivers on one slot). Run a "before" pass (agent without guards) to capture real failures, then an "after" pass. Report M1–M13 with sample sizes.

---
**Gate:** Phases 2–4 (requirements, architecture options and ADRs, multi-agent review) start after you answer the open decisions. Code starts only after you approve the architecture.
