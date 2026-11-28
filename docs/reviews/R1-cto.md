# R1: CTO and grader review of Solution Blueprint v1

Reviewer stance: pragmatic CTO and course grader. As of Fri 27 Nov 2026 14:00 IST; due Sun 29 Nov 23:59 IST (about 58 h wall clock, about 36 productive hours if solo).

## 1. Verdict
**Approve with changes.** The deterministic core and the identity model are right. The scope, the number of services and a Sunday-loaded schedule will cost marks.

## 2. Does it maximise marks?
The plan serves the mentors' signals (AgentCore, auth, the failure journey, a dashboard) but is weaker on what the **brief** grades: 6 deliverables, 9 measures, a 5-dimension rubric.

| Brief item | Blueprint coverage | Gap |
|---|---|---|
| D1 Problem Definition Sheet + data audit | Discovery §1.6 lists 10 defects | No `audit/*.sql` with query + output per defect. No facts / estimates / assumptions / unknowns split, and no "what the snapshot cannot tell you" |
| D2 Decision register (13 decisions) | 10 **tech** ADRs | **Biggest gap.** The rubric grades the brief's 13 decisions, each with its stated evidence (example chats, ETA rule on 2 messages, check on 3 shipments, refusal messages…). Tech ADRs are optional |
| D3 Prototype + README with library versions | S1–S6 | Version pinning not planned |
| D4 Scenario run (6 must-show items, **ends in escalation**) | 40-case golden set | No script that maps 1:1 to the 6 items and saves transcripts |
| D5 Integrity proof | Strong (10/50-way race) | Add a negative control: the same test without the constraint shows a double booking |
| D6 Client readout | Sun PM | Squeezed into the last slot |
| Optional scheduling tool | batch.py + FCFS baseline | 80% already planned, so claim it cheaply. Must-show item 7 needs a re-sequence after an ETA update or gate-in |
| 9 measures | M1–M13 | Lead with the brief's 9. "Driver waiting (gate-in→dock-in)" and "slot utilisation" need simulated timestamps in the replay |
| Boundaries: a person approves | F8 triggers | Missing: **driver safety** (accident, injury, fatigue), penalties and compensation, regulated loads and emergencies, contradictory data. These must be deterministic triggers |

Mentor items also missing: a presentation persona, and cost per exception vs coordinator minutes. **Over-weighted:** 9 external services, the React console, P1 extras, 40 golden cases, 13 metrics, Presidio, Locust.

## 3. Scope realism
The schedule starts **Saturday**, wasting about 8 h of Friday, and stacks deployment and all prose deliverables on Sunday. If deployment slips, the documents go too.

**Ranked cut list (cut first → last):**
1. All P1 work: Telegram, proactive messages, the third-party warehouse email flow (drop REQUESTED / 30 min), OTP. Keep Hindi at 20 minutes: a Devanagari regex plus a "reply in Hindi" flag.
2. React + Vite + shadcn + Vercel → one Streamlit app with two pages (driver chat, coordinator console).
3. Console: down to 3 views. A dock timeline (plotly), tickets with resolve/approve, and measures. Drop the queue UI, the holds view and batch override.
4. The **live** contention window (F7). Replace it with a pure `allocate(requests, snapshot)` function for the replay and the optional scheduling tool. Live path: the first valid commit wins, guarded by the database; a CRITICAL bump becomes a ticket. This removes a worker, a queue state and a driver kept waiting.
5. Presidio → regex masking (phone, vehicle registration, licence). The spaCy model also threatens AgentCore's 250 MB zip limit.
6. LLM injection classifier → regex flags only. Tool scoping is the real defence.
7. Golden set from 40 → 15 (the 6 must-show items, ladder cases, 4 adversarial).
8. F12 runtime alerts → reuse the D1 audit SQL as the console's "Data alerts". One artefact, two marks.
9. Locust and the two-model comparison → only if D5 is green and the harness takes a model environment variable.

**Single riskiest item:** the deployed chain (Cognito → gateway → AgentCore → scope token → capacity API), scheduled for **Sunday morning**. The class demo broke on exactly this (401s, Python 3.12, IAM user vs role, quotas). Build a walking skeleton **tonight**.

**Hidden technical blocker (verified on the snapshot):** with occupancy = slot start + unload + 10 min, active seed bookings **already overlap**: APT1007↔APT1014A, APT1014A↔APT1017 (D1) and APT1002↔APT1004 (D2). Postgres cannot add an `EXCLUDE` constraint as `NOT VALID`, so the load fails. Pick a legacy policy in ADR-02: `occupies = NULL` for legacy rows, or clip them to the slot window and raise a data alert. Also:
- extend the `appointment_status` CHECK for HELD / EXPIRED / RELEASED;
- on confirm, demote the old row **before** promoting the new one (`ux_current_active_appointment_per_shipment` checks each statement).

## 4. Technology choices
| Area | Option | Label | Benefits | Drawbacks |
|---|---|---|---|---|
| Agent hosting | **AgentCore runtime (plan)** | Recommended in course | Graded and taught; matches the kiosk pattern | Deploy friction; account quota risk |
| | FastAPI in-process (Option B) | Recommended in course (class `api.py`) | Fastest; same code | Weaker deployment story |
| Topology | **Capacity as a Python package imported by the runtime and console**, not a separate hosted API | Also available | Drops one host and the scope-token hop; identity still closed over in tools | Weaker service boundary. Correctness rests on the DB, which is where it belongs |
| Framework | **LangChain tool loop + code state machine (plan)** | Recommended in course | Kiosk reuse; LangSmith traces automatically | Hand-rolled stage gating |
| | LangGraph checkpoints | Recommended in course (mentioned 10-27, not coded) | Native forced sequence | New learning curve; no time |
| | Strands | Also available | AWS-native on AgentCore | Not taught; no examples |
| Database | **Neon Postgres + EXCLUDE (plan)** | Recommended in course | Strongest integrity proof; hosted | Migration plus the legacy-overlap blocker |
| | SQLite (supplied) + `BEGIN IMMEDIATE` + overlap trigger | Recommended in course (class used it) | Zero migration; single writer makes it serialisable | Not shareable across hosted services |
| Chat history | Upstash Redis (plan) | Recommended in course | Kiosk `history.py` reuse | One more service |
| | Postgres messages table | Also available | One store; fits "Redis is a cache" | Diverges from the class pattern |
| Frontend | React / shadcn / Vercel (plan) | Also available | Polish | 6–10 h solo; not graded |
| | **Streamlit** | Recommended in course | Chat + plotly Gantt in hours | Plain look |
| Auth | **Cognito, pre-seeded users (plan)** | Recommended in course | Mandatory; pool exists | Needs a `sub → driver_id` mapping table (not in the plan) |
| Model | **Gemini 2.5 Flash via OpenRouter (plan)** | Recommended in course | Cheap; known config | External key |
| Scheduling | **Greedy + transparent rules (plan)** | Recommended in course ("start simple") | Explainable | Not optimal |
| | OR-Tools CP-SAT | Also available (brief further reading) | Optimal sequence | Needs justification and time; P2 |
| PII | Presidio (plan) | Recommended in course (mentioned) | Broad detection | Heavy; zip size |
| | **Regex masking** | Recommended in course (preference order) | Fast; deterministic | Narrower coverage |
| Evals | **LangSmith + pytest invariants (plan)** | Recommended in course | Taught; supports the custom dashboard | None that matter |

## 5. Top 10 changes (priority order)
1. **Start now.** Friday: kiosk skeleton, Neon load with the legacy policy, D1 audit SQL, and an AgentCore + Cognito walking skeleton (2 h timebox, else Option B).
2. **Replace the ADR list with the brief's 13-decision register.** Each row gives an answer, a reason and an evidence link produced by the tests and the scenario run. Keep only 3 tech ADRs: no-overlap, LLM never allocates, AgentCore.
3. **Write `scenarios/run.py`.** It covers the 6 must-show items in order, ends with SHP1015 escalating, saves markdown transcripts and computes the 9 brief measures. This is D4 plus the measures evidence plus the presentation demo.
4. Fix the EXCLUDE / seed conflict and the status CHECK, and order the replace transaction (§3).
5. Split the score. Order requests lexicographically (priority, then planning ETA, then request time), so policy violations are checkable. Rank options by wait, lateness, after-hours and others moved. The current formula mixes per-truck and per-option terms: `priority_w` cannot rank one driver's options.
6. **Options = existing `slot_id`s** plus a real-occupancy check. The blueprint mixes slots with free intervals, which breaks `ux_active_appointment_per_slot` semantics.
7. Add deterministic human-approval triggers: safety words, penalties and compensation, regulated or emergency loads, contradictory data, confirmation failure (OM004).
8. Cut to the §3 list: Streamlit with 3 console views, no live batch window, regex PII, 15 golden cases.
9. **Feature freeze Sun 14:00.** Then D5 negative control, D2, D6 (one non-technical page), README with pinned versions, and a 10-minute deck for the Head of Ops (problem ≤2 min; cost vs coordinator minutes; 3–4 failure→eval→guardrail stories).
10. Tear down AgentCore and App Runner after the demo recording, and note it in the README. Credits burn.
