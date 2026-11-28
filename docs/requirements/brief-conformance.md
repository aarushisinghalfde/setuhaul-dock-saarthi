# Brief conformance check (brief p.1–10 → our plan)

Checked 27 Nov 2026 19:30 IST against the full brief text. ✅ = covered (where) · 🔧 = gap found → fixed now (where).

## Page-by-page
| Brief says | Status | Where in our plan |
|---|---|---|
| **p1** Answer late drivers; **prove correct when ten drivers want the same slot** | ✅ | F6/F7; race test 10/50 + negative control (eval-plan L3) |
| p1 Scale: 280–360 loads/day, 6 facilities, 32 docks, 190–240 appointments, 15–25 exceptions, 20–35 messages/30 min, 5 coordinators, 0 GPS. "Design for the scale; test on the snapshot" | 🔧 **G5** | NFRs said "designed for" but nothing proved it. **Added:** seeded synthetic network (6 facilities, 32 docks, about 300 loads/day) for the allocator replay + Locust spike at 35 messages/30 min (eval-plan L10/L11) |
| p1 Terms: dock door, slot (one active booking), compatible dock (reefer/heavy few choices) | ✅ | Claims model; feasibility (LLD §3.1) |
| p2 ETA can be wrong; exception starts a conversation; **detention** = cost of a poor schedule | 🔧 **G6** | "Waiting" was measured, detention wasn't named. **Added metric:** detention minutes (dock-in − (slot start + grace)), replay + run.py |
| p2 Six stages; only the dock stage is scarce | ✅ | Discovery; capacity engine only on the dock stage |
| p2 **Five parties, each needs something:** driver (choices, instructions, confirmation); **dispatcher/carrier (revised plan, escalation status)**; SetuHaul ops (one consistent view); warehouse planner (feasible arrivals, no overbooking); **consignee (reliable revised arrival info)** | 🔧 **G1** | Driver/ops/planner were covered; **carrier and consignee weren't informed.** **Added F25:** notification outbox (`operational_messages`): on booking change, escalation or cancel, send to the carrier dispatch (revised plan + escalation status) and the consignee (revised arrival window); email simulated; delivery status tracked (OM004-style failure → tier 3) |
| p3 No live GPS; **ETA comes from plan, driver declaration, warehouse estimate or operations override** | 🔧 **G2** | Driver declarations were covered. **Added F26:** console ETA override / warehouse estimate (source + reason recorded in `eta_updates`, audited); planning-ETA precedence: ops override > gate-in > warehouse estimate > driver (with confidence) > plan |
| p3 "Read one message like an FDE": ask driver (what broke & fixed? repair vs total delay? latest finish? see options or book?) vs check backend (which shipment, current appointment, priority, compatible docks, arrived/held) | ✅ | F3/F4; decision register D1; LOOP 01/02/08 |
| p3 Agent helps at the edges; layer table (conversation / business tools / scheduling logic / database / human ops) | ✅ | HLD §2/§5; ADR-001 |
| p3 Workflow vs agent: simplest solution | ✅ | ADR-006/007; LangGraph code-routed |
| p4 Problem branches: replies; rescheduling; warehouse constraints; truck & driver constraints (vehicle, load, **next pickup**, latest finish); many requests | ✅ | Feasibility rule 7 (driver window); THR002 downstream commitment |
| p4 **Both writes within seconds: what does the service do, what does each driver hear?** | ✅ | Unique claims → one wins; the other gets "just taken" + new options (D11 refusal copy) |
| p4 Five steps: Frame → Design → Build → Break → Defend (+ optional scheduling tool) | ✅ | IMPLEMENTATION-PLAN M0–M9 |
| p5 Build: conversational service; **capacity layer that holds, confirms and releases**; escalation path; double-book test; optional scheduling tool | ✅ | F6 (hold/confirm/release), F11, L3, F7 |
| p5 Six deliverables (incl. **library versions in README**) | ✅ | PRD §6 RTM |
| p5 Scenario run must show 1–7 | ✅ (🔧 item 7) | v2.1 §F. **Fixed:** item 7 now uses the brief's own seeds **SHP1002, SHP1003, SHP1004, SHP1006** (SHP1004 was missing) |
| p6 Snapshot: 18 tables, 2 facilities, 9 docks, 21 shipments; views | ✅ | Data audit |
| p6 "Find the gaps and blocked windows, then which gaps one specific truck can use" | ✅ | Console Gantt + `search_options` per truck |
| p7 **Ladder of situations 1–6 + optional** | 🔧 **G4** | Listed loosely. **Added an explicit ladder → loop/test table** (below) |
| p7 Level 5 "world changes mid-conversation": **SHP1005 (D3 breakdown), APT1008 (cancellation frees capacity), THR009 (duplicate), SHP1002 (overrun)** | 🔧 **G3** | Re-offer on a lost slot was covered; **a dock event invalidating a CONFIRMED booking (SHP1005 on broken D3) and an overrun pushing the queue (SHP1002 → SHP1004) had no flow.** **Added LOOP 15 dock-event re-plan:** event → engine re-checks affected bookings → proactive new options (tier 1 if same-day feasible, else tier 3) → driver + carrier notified; overrun extends occupancy and shifts dependent planning ETAs |
| p7 Entity model | ✅ | LLD §2 |
| p8 Data is evidence: find issues + prove each with a query; **what don't the two partial unique indexes cover?** | ✅ | Discovery §1.6; audit SQL; slot-claims ADR-002 |
| p8 13 decisions with evidence | ✅ | Decision register |
| p9 Measures (9) + rubric (5 dimensions) | ✅ | PRD RTM; eval-plan |
| p9 Boundaries: agent never decides alone (same capacity to two drivers; vehicle fits dock; ranking when rules conflict; booking committed in system of record) | ✅ | ADR-001; taps; engine |
| p9 Person approves/takes over: **safety; penalties, compensation, customer commitments**; no feasible slot; contradictory data, regulated loads, emergencies | 🔧 **G7** | Customer commitments weren't a trigger. **Added to tier 2:** a revised arrival that breaks a consignee commitment (CRITICAL/HIGH load later than its due window) needs coordinator approval |
| p9 Out of scope; "not supplied: algorithm, tool list, slot-hold model, priority policy, answer table" | ✅ | All designed by us |
| p10 Scheduling tool reads structured data only; returns a sequence or ranked options; **"Start with a simple dispatch rule and a transparent score. Move to constraint programming only if you can explain why."** | 🔧 **G8** | We picked CP-SAT up front. **Fixed:** build **greedy + transparent score first** as the baseline; adopt CP-SAT only if the replay shows a measurable gain (less waiting, fewer misses, fewer changes). Justification recorded in ADR-004 |
| p10 Job-shop mapping (job, machine, release time, gate-in, processing time, due time, fixed task, priority weight) | ✅ (🔧 wording) | LLD §3.3 now uses the brief's mapping terms |
| p10 "Show early, late and in-progress trucks sharing one facility" | ✅ | Must-show 7 (SHP1002 in progress, SHP1003 early, SHP1004/1006 late) |

## Ladder → coverage (G4)
| Level | Situation | Seeds (brief) | LOOP / test |
|---|---|---|---|
| 1 | Driver only asks about options | THR011, SHP1017 | LOOP 02; golden "ask-only" |
| 2 | Message misses key facts | THR003, SHP1013, THR010, DRV004 | LOOP 01 clarify, LOOP 08 (booking code binds the trip) |
| 3 | Rules and compatibility narrow choices | SHP1010, SHP1015, SHP1016, RULE005 | Feasibility unit tests; LOOP 01; tier 2 after-hours |
| 4 | Several delayed trucks chase nearby slots | SHP1006, SHP1012, SHP1013, SHP1014, SHP1009 | LOOP 05; replay; swap |
| 5 | World changes mid-conversation | SHP1005, APT1008, THR009, SHP1002 | **LOOP 15** (dock event/overrun), re-offer, LOOP 07 dedupe, cancellation frees capacity |
| 6 | No feasible slot | SHP1015, THR005, OM004 | LOOP 06; tier 3; notification-failure path |
| + | Early, late and in-progress trucks share one facility | SHP1002, SHP1003, SHP1004, SHP1006 | Scheduling tool replay (must-show 7) |

## Result
22 of 30 brief points were already covered. **8 gaps (G1–G8) are now added to the plan** (PRD F25–F27, LOOP 15, tiers, eval-plan, ADR-004, LLD wording). None changes the architecture; they add flows, metrics and tests.

## Deliverables → evidence after the build (28 Nov 2026)
| Brief deliverable | Evidence | Status |
|---|---|---|
| 1 PDS + data audit (query per issue) | `capacity/alerts.py` (one SQL per defect), 38 alerts on the snapshot, console Data alerts tab | ✅ data audit · ⏳ PDS write-up |
| 2 13 decisions with evidence | `docs/02-decision-register.md` evidence table | ✅ (5 rows flagged ⚠ with notes) |
| 3 Prototype + library versions | Repo + `README.md` | ✅ local · lock files on first install |
| 4 Scenario run 1–7, ends in escalation | `scenarios/run.py`, `results/scenario_run.json`, `results/scenario_transcript.md` | ✅ |
| 5 No double booking | `tests/test_race.py` + negative control, `scripts/evidence.py` | ✅ |
| 6 Client readout | — | ⏳ needs ROI figures |
| Optional scheduling tool | `capacity/allocate.py`, `results/replay.json`, console Metrics | ✅ |
| G1 stakeholder notifications | `notifications` outbox on every booking change | ✅ (delivery worker simulated) |
| G2 ETA override / warehouse estimate | `service.eta_override`, precedence in `repo.latest_eta` | ✅ |
| G3 world changes (LOOP 15) | `apply_dock_event`, confirm re-check, scenario item 5 | ✅ |
| G5 scale proof | synthetic 6 facilities / 32 docks, spike replay | ✅ (API load test pending) |
| G6 detention | `detention_risk_over_120_min` in the scenario measures | ✅ |
| G7 customer commitments | tier-2 `CUSTOMER_COMMITMENT` (window 120/180 min) | ✅ |
| G8 greedy first | greedy + repair default, CP-SAT optional | ✅ |
