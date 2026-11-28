# DockSaarthi PRD (Phase 2): requirements, user stories, traceability

> **As built (29 Nov 2026).** This document records the design as planned. Where the build differs, the current
> truth is in [ARCHITECTURE.md](../ARCHITECTURE.md) and the deviations table in [PROGRESS.md](../PROGRESS.md):
> - **Region and data:** AWS **ap-southeast-2 (Sydney)**, not ap-south-1; **Supabase Postgres**, not Neon; no Redis or
>   Upstash (history and state live in Postgres).
> - **Models:** **OpenRouter** Gemini 2.5 Flash (Claude Haiku backup); the Bedrock path stays in the code but was
>   blocked on the accounts used.
> - **Hosting:** the gateway Lambda serves the web app through API Gateway (CloudFront off); the agent runs on the
>   **AgentCore Runtime**, with an in-process fallback.


Updated 27 Nov 2026 19:30 IST. Sources: brief, HLD/LLD, decision register, LOOPs.

## 1. Goal and success
- **Goal:** late drivers get a feasible, never-double-promised dock slot quickly. Coordinators handle only real exceptions.
- **Pilot success** = all gates in `engineering/eval-plan.md` met on local and AWS runs, plus the brief's 9 measures reported from `scenarios/run.py`. **No invented baselines.** The ROI uses user-supplied operations figures.

## 2. Functional requirements
| ID | Requirement | Value | Pri | Depends | Acceptance (summary) | Failure scenario |
|---|---|---|---|---|---|---|
| F1 | Driver login: driver ID + booking code → SMS OTP; password fallback; active-trip gate | Only legit drivers; trip bound | P0 | Cognito, `trip_codes` | US-1 | Guessing / lockout bypass → lockout + generic errors |
| F2 | Session bound to the trip (`sub` + trip) | No cross-trip mixing | P0 | F1 | Two trips → two isolated threads | Wrong trip rescheduled |
| F3 | Understand free text (en/hi/hi-Latn/pa) → intent + facts | Drivers talk naturally | P0 | LLM | US-2 | Misread ETA → clarify, never guess |
| F4 | Look up backend facts; ask only missing ones (≤2) | Saves driver time | P0 | Read tools | 0 questions for DB facts | Over-asking → eval flags |
| F5 | Feasible options from the engine, ranked, with reasons | Correct promises | P0 | Capacity | US-3 | Infeasible offered → re-check at tap blocks |
| F6 | Tap hold (180 s) → tap confirm; atomic replace of the old appointment | No double booking | P0 | F5, DB | US-4 + race test | Concurrent taps → 1 winner, re-offer to others |
| F7 | Contention → CP-SAT allocation + system holds; D4 lane rule | Fair, optimal use | P0 | F5 | US-5 | Solver timeout → greedy |
| F8 | Exception tiers 0–3 (code-decided) | Humans only where needed | P0 | Rules | US-6 | Wrong tier → tier eval 100% gate |
| F9 | Tier-2 approvals (one tap; 10-min system hold; timeout → tier 3) | Promise changes are approved | P0 | Console | US-7 | Approver absent → escalation |
| F10 | Swap proposal (priority conflict), atomic | Critical loads served | P0 | F9 | US-8 | Partial swap → impossible (one transaction) |
| F11 | Tier-3 hand-off: ticket + record; live chat / callback | No stranded driver | P0 | Console | US-9 | Notification failure → re-route + alarm |
| F12 | Assisted booking (extract → engine top 3 → explain → staff book) | Fast human resolution | P0 | F11 | US-10 | LLM mis-extract → staff edit; server re-check |
| F13 | Dedupe + idempotency | No duplicates | P0 | Gateway | THR009 → 1 reply | Retry storm absorbed |
| F14 | Data alerts (planted defects) | Trustworthy data | P0 | Audit SQL | 11 defects visible | Silent bad data |
| F15 | Audit trail (DB + CloudWatch + LangSmith, one `request_id`) | Disputes settled | P0 | All | Each change traceable | Missing link → test fails |
| F16 | Console: Gantt, queues (approvals, FYI, tickets, alerts), metrics | Coordinator control | P0 | API | US-11 | — |
| F17 | Multi-language replies (facts from templates); **language ID by script rules + our own n-gram model (handles Hinglish)**; translation by LLM; **staff see English translation + original everywhere; staff replies auto-translated with preview; numbers/times preserved** | Driver adoption | P0 | i18n | Script match 100% | Wrong script → 1 retry, then English |
| F18 | Policy Q&A from `facility_rules` | Fewer calls | P0 | Read tool | Rule cited | No rule → "will check" |
| F19 | ETA-slip risk model (buffer + badge) | Fewer missed slots | P1 | Generator | AUC ≥ 0.7 (synthetic) | Model off → buffer 0 |
| F20 | Proactive "slot at risk" message | Earlier rebooking | P1 | F19 | Event fires on threshold | — |
| F21 | "Request a call" (low-priority callback) | Driver reassurance | P0 | Tickets | Ticket created | — |
| F22 | Kill switch (tickets-only mode) | Safe fallback | P0 | SSM | Toggle → agent off | — |
| F23 | Third-party warehouse confirmation (email) | Realism | P1 | — | Simulated reply | — |
| F25 | **Stakeholder notifications (brief p.2 five parties):** on booking change, escalation or cancel, an outbox message (`operational_messages`) to the carrier dispatch (revised plan + escalation status) and the consignee (revised arrival window); email simulated; delivery status tracked; a failed send → tier 3 | Every party informed | P0 | Outbox | Each confirmed change → 2 outbox rows with status | Silent failure (OM004) → tier 3 |
| F26 | **ETA sources:** console ETA override / warehouse estimate with source + reason; precedence: ops override > gate-in > warehouse estimate > driver (confidence) > plan | Correct planning ETA | P0 | Console | Override changes the planning ETA; audited | Conflicting sources → highest precedence + alert |
| F27 | **Dock-event re-plan (LOOP 15):** a breakdown/maintenance/overrun hitting CONFIRMED bookings → engine re-checks → proactive options (tier 1 same-day, else tier 3); overrun extends occupancy and shifts dependent planning ETAs | World changes handled | P0 | Engine, events | SHP1005 (D3 breakdown) re-planned; SHP1002 overrun pushes SHP1004 | Missed re-plan → alert |
| F24 | WhatsApp/Telegram, voice, GPS/FASTag, CP-SAT multi-facility, more languages | Future | P2 | — | — | — |

## 3. Non-functional requirements
| Area | Requirement |
|---|---|
| Performance | p95 first reply < 6 s; turn cap 25 s; CP-SAT ≤ 2 s; option search < 300 ms |
| Reliability | Secondary model + deterministic fallback; lazy expiry + sweeper; idempotent writes |
| Availability | Pilot hours; Lambda warmers; no SLA beyond the demo |
| Scalability | Designed for 6 facilities / 32 docks / 35 messages in 30 min; tested with a Locust spike (stub LLM) |
| Security | Cognito, RBAC deny-by-default, facility scope, RLS, CloudFront-only API, IAM least privilege, secrets in SSM |
| Privacy | Minimisation, PII masking, masked telemetry, DPDP notes, retention limits |
| Maintainability | Config-driven rules (YAML), typed Python, ruff, tests, docs updated per slice |
| Observability | Structured logs, CloudWatch metrics/alarms, LangSmith traces/evals, audit table |
| Accessibility | Mobile-first, large tap targets, high contrast, language chips, simple words; WCAG AA contrast |
| Cost | < USD 0.02 per resolved exception; infra on free tiers / credits; Budgets 5/10/20 USD |
| Data retention | Chat 30 days; audit 1 year; logs 14 days |
| Recovery | Neon branch per migration; versioned agent zips; CloudFront/S3 versioning; kill switch |

## 4. User stories (Given / When / Then)
- **US-1 Login.** *As a driver, I want to log in with my driver ID and booking code, so that I reach my trip quickly and safely.* Given DRV006 with an active trip and code K7Q2M9, when they enter both and the SMS OTP, then they land in their trip chat. Given a cancelled trip (SHP1019), then login is refused with the dispatch contact. Given 5 wrong attempts, then a 15-min lockout.
- **US-2 Report delay.** *As a driver, I want to say I'm late in my own words, so that I don't fill forms.* Given "late by one hour" (THR003), when sent, then the agent asks exactly one clarifying question and records an ETA with LOW confidence.
- **US-3 See options.** *As a driver, I want 2–3 slot options with reasons, so that I can choose.* Given a recorded ETA, then the cards show only feasible slots (dock type, weight, events, hours) with a reason and "not reserved yet".
- **US-4 Book.** *As a driver, I want to tap to hold and confirm, so that my slot is guaranteed.* Given an offer, when I tap Hold then Confirm within 180 s, then my old appointment is replaced and I see "Confirmed D2 12:00". Given another driver confirmed first, then I see "just taken" + new options.
- **US-5 Contention.** *As SetuHaul, I want competing requests allocated by policy, so that critical loads and waiting are optimised.* Given SHP1006/1012/1013/1014 at once, then CP-SAT allocates with 0 priority violations and the allocated drivers get system holds.
- **US-6 Tiers.** *As a coordinator, I want only real exceptions to reach me, so that I'm not flooded.* Given a same-day rebook, then it is auto-booked with an FYI flag (tier 1). Given no feasible slot, then a tier-3 ticket.
- **US-7 Approve.** *As a coordinator, I want to approve after-hours starts and bumps in one tap, so that promises change only with consent.* Given a tier-2 item, when I approve, then the booking commits and the driver is notified; when I reject, then the driver gets alternatives.
- **US-8 Swap.** *As a shift manager, I want a proposed swap for a critical load, so that it isn't delayed.* Given SHP1014 (CRITICAL) needs the slot SHP1013 holds, when I approve, then both bookings change atomically and both drivers are notified.
- **US-9 Hand-off.** *As a driver with no feasible slot, I want a human to take over with full context, so that I don't repeat myself.* Given SHP1015, then a ticket with ETA, constraints and options tried is created, and I'm told who will contact me and by when.
- **US-10 Assisted booking.** *As a coordinator, I want the system to pre-fill details and recommend slots, so that I book in under a minute.* Given a tier-3 thread, when I click Assisted booking, then I see an editable form, the engine's top 3, the explanations, and booking completes atomically.
- **US-11 Console.** *As a coordinator, I want a live dock timeline and queues, so that I see conflicts and alerts at a glance.* Given my facility, then the Gantt, approvals, FYI, tickets and data alerts are scoped to it.

## 5. Scope
- **MVP (local-verified):** F1–F18, F21, F22. Jaipur facility. Seed data + synthetic spike.
- **Pilot (AWS):** MVP on ap-south-1, plus F19 (and F20 if time allows). Demo users: seeded drivers and staff.
- **Out of scope:** route optimisation, GPS, carrier selection/pricing, autonomous safety decisions, customs/hazmat, WhatsApp production, DLT-registered SMS.
- **Known limitations:**
  - snapshot data (4 Aug) with a pinned clock;
  - SMS sandbox (verified numbers only);
  - synthetic history for the ML model;
  - no real warehouse/email integration.

## 6. Requirements traceability matrix
| Brief item / measure | Requirements | Design | Test / evidence |
|---|---|---|---|
| D1 PDS + audit | F14 | LLD §2 data_alerts | `audit/*.sql`, `scripts/evidence.py` |
| D2 13 decisions | All | Decision register | Evidence links |
| D3 Prototype | F1–F22 | HLD/LLD | README + tests |
| D4 Scenario run | F3–F12 | LOOPs 01–14 | `scenarios/run.py` transcripts |
| D5 Integrity proof | F6, F7, F10 | LLD §3.4 | Race test + negative control |
| D6 Client readout | — | — | `docs/06-client-readout.md` + `scripts/roi.py` |
| Optional scheduling tool | F7 | LLD §3.3 | Replay CP-SAT vs greedy vs FCFS |
| Measure: time to usable outcome | F3–F5 | — | run.py |
| Brief p.2 five parties | F16, F25, F26 | Outbox, console | Notification rows + status |
| Brief p.7 ladder level 5 | F27, F6, F13 | LOOP 15 | SHP1005/SHP1002 replay |
| Brief p.1 scale | NFR | Synthetic 6-facility network | Locust + replay at scale |
| Measure: resolved without takeover | F8 | — | Tier distribution |
| Measure: conflicting allocations | F6, F7 | — | Race test |
| Measure: options later infeasible | F5, F6 | — | Tap re-check rejects |
| Measure: no-slot escalations handled | F11 | — | Hand-off completeness |
| Measure: avg driver waiting | F7 | — | Replay (+ **detention minutes**) |
| Measure: slot utilisation | F7 | — | Replay |
| Measure: priority violations | F7, F10 | — | Replay check |
| Measure: clarification turns | F4 | — | run.py |
| Boundaries (agent never decides alone) | F5–F10 | P1, tiers | Tool-scope tests, RBAC matrix |
