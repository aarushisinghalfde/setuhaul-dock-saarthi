# HANDOFF: DockSaarthi (SetuHaul Mini Project 2)

Written: Fri 27 Nov 2026, 14:30 IST · **Deadline: Sun 29 Nov 2026, 23:59 IST** (LMS: "Mini Project 2, Due on 29 Nov, 11:59 PM")
Status (27 Nov ~19:00): **Planning complete up to the Phase 4 approval gate.** Blueprint v2 + **v2.1 changes** (which override v2), 12 LOOP files, the 13-decision register draft and the approval checklist are all written. Review round 2 (R4 CTO, R5 staff/security) has been applied. **Waiting for the user's approval of `docs/architecture/06-approval-checklist.md`. NO CODE YET.**

Project docs saved alongside this handoff (claude.ai Project "capstone-project", folder `claude/docksaarthi/`):
- `00-HANDOFF.md` (this file)
- **`LINKS.md`**: every repo, local path, LMS lesson, reference repo and verified source in one place
- `01-discovery-report.md` (Phase 0+1)
- `02-solution-blueprint-v1.md`
- `03-options-matrix.md`
- `course-notes/A–E` (digests of 31 class transcripts)
- `reviews/R1-cto.md`, `R2-staff-engineer.md`, `R3-security-sre.md`

---

## 1. How the user wants to work (follow strictly)
1. Follow the user's "AI Project Architect & Engineering Orchestrator" prompt, phase-gated:
   - Phase 0 discovery → 1 problem definition → 2 requirements → 3 architecture options + ADRs → 4 multi-agent review and **approval gate** → 5 plan → 6 build in vertical slices → 7 tests/evals → 8 security → 9 deploy → 10 pilot → 11 handoff.
   - **Do not write application code until the user explicitly approves the finalized plan** (model, web app/dashboard architecture, all flows mapped).
2. **Keep asking the user questions** while planning and building, using multiple-choice questions.
   - For each option, label **"Recommended in course"** or **"Also available"**, with **benefits** and **drawbacks**.
   - If something better than the plan exists, raise it and decide together.
3. The user's 14-point checklist:
   - understand the issue; define personas; use all course notes; **success metrics first**; edge cases with answers; a complete, simple solution;
   - **find a secure UI-building skill/MCP on GitHub (security-vet before installing)**;
   - think through AgentCore, log visibility, evals and the AWS audit trail; **run multiple agents (architect, critical reviewers, CTO…)**;
   - **write workflow + LOOP .md files before development**; map every flow before implementing;
   - well-designed system prompts, guardrails and evals; **RAGAS or LangSmith**;
   - expose all interfaces as an app; capture tool-evaluation metrics; document model / vector-DB choices with comparisons; evaluate faithfulness, groundedness, recall, precision and MRR.
4. **Repo hygiene + local first (27 Nov 18:05):** keep the commit history clean (Conventional Commits, feature branches, squash merges, no secrets or WIP on main, ask before push). Decide, build and evaluate everything **locally** (docker-compose + tests + race test + scenario run + evals). Proceed to the next slice or a cloud deploy only after the local evaluation passes and the user has seen the results.
5. Method parity with the FDE case template `niti007/paynest-support-discovery` (Discover → Diagnose → Architect → Solutionise): **reference checklist only** (user, 27 Nov 18:10). Our plan is more detailed, which is fine. Fold its points (claims classification, IS/IS NOT, cost-ranked gaps, evidence→architecture table, Release 0, rollout) into the PDS and readout naturally while building; they are not new scope. See `docs/architecture/07-comparison-paynest-discovery.md`.
6. Living docs in the repo (`/docs/discovery`, `/requirements`, `/architecture/adr`, `/planning`, `/engineering`, `/operations`) plus a progress tracker.

## 2. The assignment (brief: "SetuHaul Logistics: FDE Challenge Project Brief", 10 pp)
- **Problem:** drivers message SetuHaul when late. Build the conversational service that answers them and **prove it stays correct when ten drivers want the same dock slot**.
- **Scale:**
  - 280–360 loads a day;
  - 6 facilities, 32 docks;
  - 190–240 appointments a day;
  - 15–25 exceptions a day, and 20–35 messages in 30 minutes during a spike;
  - 5 coordinators per shift;
  - **0 GPS**.
- **Six deliverables:**
  1. Problem Definition Sheet plus data audit, with a query proving every issue.
  2. Decision register: **the brief's 13 decisions** (p.8), each with its evidence.
  3. Working prototype, with library versions in the README.
  4. Scenario run (must-show items 1–6, **ends in an escalation**; item 7 optional scheduling tool).
  5. Integrity proof: concurrent requests for one slot, no double booking.
  6. Client readout (plain language, for the head of operations and the warehouse planner).
  - Optional: a facility-level scheduling tool compared with simple dispatch rules.
- **Measures:** time to usable outcome; share resolved without takeover; conflicting allocations; options later found infeasible; no-slot escalations handled; driver waiting; slot utilisation; priority-policy violations; clarification turns.
- **Rubric:** framing and data audit; conversation design; capacity integrity; failure and escalation; decision defence.
- **Boundaries:**
  - the agent never decides capacity, dock fit, ranking under rule conflicts, or commits;
  - a person handles safety, penalties, no-slot cases, and contradictory data, regulated loads or emergencies.
- **Data:** SQLite snapshot of 4 Aug 2026 (Asia/Kolkata); 18 tables; views `v_latest_eta`, `v_slot_availability`, `v_inbound_operational_state`, `v_current_facility_queue`; partial unique indexes `ux_active_appointment_per_slot` and `ux_current_active_appointment_per_shipment`. The user must re-attach `SetuHaul_Data_Package.zip` in a new chat (db, schema SQL, dictionary, ER png, guide).

## 3. Key data findings (proved with queries earlier)
1. **Overweight dock bookings:** SHP1014 (21,000 kg) pending on D1 (max 20,000); SHP1005 (20,500 kg) confirmed on D3 (max 20,000).
2. **Unloads longer than their slot:** 7 active bookings need 60–75 minutes in 60-minute slots (11 of 19 non-heavy shipments exceed 60 minutes once changeover is added).
3. **Bookings still held that can't be met:** SHP1006 (ETA 11:20, slot 10–11), SHP1015 (ETA 18:30, slot 17–18), SHP1017 (ETA 12:45, slot 12–13).
4. **Dock events not reflected in slots:** the D3 breakdown (09:15–13:00) leaves the 09:00 slot open with SHP1005 confirmed on it; the D2 overrun isn't reflected; `v_slot_availability` ignores dock events.
5. **Impossible driver/vehicle assignments:**
   - DRV007 is driving two trucks in transit at once (SHP1007, SHP1016);
   - DRV001/VEH001 left Neemrana at 08:15 but gated out of Jaipur at 08:50;
   - VEH015 is heading to Jaipur (SHP1006) and also due to leave Noida at 10:00 (SHP1021);
   - VEH003/DRV003 explains the SHP1018 no-show (the same truck was at the gate with SHP1003).
6. **Mislabelled ETA source:** SHP1002/1009/1010/1011 have a latest ETA that differs from the original with no ETA update behind it, yet the view says the original plan with HIGH confidence.
7. **No single "now"** across tables (rows run from about 10:15 to 16:30). Use an injectable scenario clock.
8. **Silent confirmation failures:** OM004 failed (night.shift@ isn't in contacts); OM002 is still queued; CON005 has no email.
9. **Dedupe key not unique:** EXC001 and EXC009 share it; the retry opened a separate thread, THR009.
10. **4 live shipments have no booking:** SHP1012, 1016, 1018, 1021.
11. **Seed bookings already overlap** once real unload time is counted: APT1002↔APT1004 (D2), APT1007↔APT1014A↔APT1017 (D1). A strict no-overlap constraint fails on load.
- **Priority conflict to demo:** SHP1014 (CRITICAL, ETA 11:25, 75 min) vs SHP1013 (NORMAL, LOW-confidence ETA, pending D2 11:00, email still queued).
- **The backend narrows THR010:** DRV004 is already in the yard with SHP1004, so "late 45 min" most likely means SHP1020.

## 4. What mentors said (Sameer Dubey "SD"; full digests in course-notes A–E)
- Use **everything taught**. **Solution weighs more than the problem.** Problem in ≤2 minutes of a roughly 10-minute presentation pitched to a persona.
- **The LLM only replaces a human conversation or makes a decision.** Scheduling must be deterministic (rules, YAML, heuristic or solver): an "AI picks the slot" design gets **negative marks**. "Even a sample algorithm gets full marks."
- **Build a coordinator tool on the algorithm first, then the agent** (11-05). Next-best-action before any tool call (24 Nov bug: the agent kept scheduling after "I'm on time"). Track an "unnecessary scheduling" metric with an LLM judge plus traces.
- **Must show:**
  - auth (Cognito; "without it you just have a demo"); **trip-gated login** (only drivers with an in-progress trip); conversation keyed on session + trip;
  - idempotency; dedupe; no cross-customer leaks;
  - HLD L1/L2;
  - **3–4 real failures → observed in LangSmith → eval → guardrail**; eval rubrics with reasons;
  - **custom dashboard**; cost analysis; edge cases (the planted bad data counts as a bonus if detected and resolved).
- **Allowed:** add tables and synthetic data; assumptions (5 coordinators always available; gate-to-dock varies; warehouse confirmation expires in about 30 min); web app instead of WhatsApp; Telegram optional.
- **Batch** contending requests in about a 5-minute window. Pushing back a booking for priority is allowed (check the truck's next planned trip). Two warehouse types: own facility auto-books, third-party gets an email/confirmation.
- **Silent driver:** nudge 1–2 times, then raise an admin ticket.
- **Language:** reply in the driver's language, detected by **script/regex, not an LLM**.
- **MP1 criticisms to avoid:**
  - LLM bulk classification;
  - trusting LLM confidence scores;
  - escalating everything;
  - no dedupe;
  - no success/failure criteria;
  - insight without action;
  - unbacked numbers;
  - ignoring scale;
  - passing whole DB results to the LLM.
- **Class stack (kiosk repo, likely github.com/sameerzz/kiosk-agent-core):**
  - Gradio → FastAPI `api.py` → `authentication.py` (Cognito JWT: signature, issuer, expiry, client_id, token_use) → `sessions.py` (Redis, ownership 403) → `history.py` (Redis JSON) → `agent.py` (LangChain tool loop) → `tools.py` (`make_tools(token)` closures; IDs never tool arguments) → `database.py`;
  - OpenRouter (Gemini 2.5 Flash / GPT-4o-mini);
  - LangSmith (`LANGSMITH_TRACING/API_KEY/PROJECT`);
  - **AgentCore deploy:** zip via `compress.py` → S3, **Python 3.12** (3.13/3.14 fail), `runtime.py` (`from api import app`, port 8080, `/ping` and `/invocations`), environment variables in AgentCore config, never `.env` in the zip;
  - IAM user with an inline `bedrock-agentcore:InvokeAgentRuntime` policy on the runtime + DEFAULT endpoint ARNs;
  - `invoke_agent_runtime` session ID ≥33 characters;
  - debug via CloudWatch.
- **Evals (10-27):** never on day one; label traces; error taxonomy (5 lenses: input / trajectory / decision / dependency / outcome); ideal path (check_booking → ask → check_slots → ask again → reschedule); LLM-as-judge with rubric vs code checks; online vs offline golden set; "I rely on sequence, not prompts".
- **Prove It Works (11-02):** a numeric gate per box; cost per case vs the human baseline; RAG judged on retrieval and faithfulness (RAGAS: faithfulness, answer relevancy, context precision/recall).
- **Hardening layers (session 6 whiteboard):** auth, IAM backend, Cloudflare/API protection, PII (Presidio), model routing (LiteLLM), DB row-level security (Supabase/Neon), guardrails.

## 5. Decisions made by the user
| Topic | Decision |
|---|---|
| Agent / repo name | **DockSaarthi** / `docksaarthi` |
| Framework | **LangChain tool loop + LangGraph** (for the enforced stage sequence and human-in-the-loop) **on AgentCore** |
| RAG | **Small policy/SOP RAG + RAGAS** (facility rules, driver FAQ, SOPs). Must be justified and evaluated: faithfulness, context precision/recall, MRR. Vector DB choice and comparison to be documented |
| Write path | **Driver taps an option card** to hold and confirm. The LLM gets no write tools |
| Backend host | **FastAPI on AWS Lambda + API Gateway**, with **scheduled Lambda warmers** (EventBridge) for cold starts |
| Web front end | Static web app on **S3 + CloudFront** (user asked about this). The user asked "how was PayNest built?", which I couldn't find. The user then asked me to **suggest the approach** (see §7) |
| IaC | **Terraform** so it runs both in the cloud and locally (docker-compose locally) |
| Slot model | User asked: **"can't we use a combination of all three based on use cases?"** Proposed hybrid in §7; needs confirmation |
| Earlier | Coordinator console + driver chat; Hindi/Hinglish desired; Telegram/WhatsApp optional |
| **Slot model (27 Nov 17:10)** | **Approved hybrid:** (1) fixed single slot for legacy bookings and loads that fit one slot; (2) consecutive-slot claims for loads longer than one slot; (3) coordinator-approved "squeeze" into a slot's idle tail. One shared occupancy check |
| **Long loads** | **Soft preference** (the scorer prefers D2/D4, the 25 t docks) + consecutive-slot fallback + a coordinator **"long-load lane" toggle** for spike days. The replay compares both. Data: only 4 of 15 standard loads are 70–75 min. A fixed dedicated dock was rejected (≈50% idle) |
| **Changeover** | **10 min, overflow-only.** Derived from `facility_checkins`: dock-in→unload start 3–5 min, unload end→gate-out 8 min (8–13 min turnover). A load that fits its slot takes 1 slot (marked "tight" at the edge, next truck gets a planning buffer). Only loads longer than the slot take 2 slots. Configurable per facility. Pitch: "a slot is dock time, not unload time" |
| **RAG** | **DROPPED** (user's call; supersedes the earlier "small policy RAG"). LangGraph orchestrates; pre-written parameterised SQL tools; policy answers from `facility_rules`. Faithfulness/groundedness still evaluated against **tool outputs** (RAGAS faithfulness with tool output as context + LangSmith judges). No vector DB or embeddings |
| **LLM layer** | **LangChain `init_chat_model`**, config-driven: `ChatOpenAI` with the OpenRouter base URL, or `ChatBedrockConverse`, switched in `config/models.yaml`. No LiteLLM. We build our own simple fallback (try primary, then secondary) and record cost from token usage |
| **Front end** | **React + Vite**, static build on **S3 (private) + CloudFront (OAC)**, Terraform-managed. Driver chat (mobile, tap-to-pick option cards, localized) + coordinator console (dock Gantt, queue, tickets, data alerts, metrics) |
| **Team** | **Solo.** Scope trimmed to 1 person × about 50 h |
| **Region** | **ap-south-1 (Mumbai)** for everything. AgentCore Runtime is available there; AgentCore Evaluations/Policy are not, which doesn't matter because evals run in LangSmith. **New Cognito pool in Mumbai** (the class pool's eu-north-1 has no AgentCore Runtime) |
| **Persona** | **Design for all:** one core pitch plus a short section each for Ops Head (brief's readout audience), CTO, CEO, warehouse planner, driver |
| **Languages** | **English, Hindi, Hinglish (romanised), Punjabi** (Gurmukhi + romanised). Data basis: 11/15 drivers in the Hindi belt, 1 Punjabi (Ludhiana). Marathi/Gujarati/Bengali/South Indian are roadmap |
| **Language handling** | Driver **profile language** (chips at login) + **deterministic Unicode-script auto-switch** per message (no LLM detection call). LLM reads any language and returns English structured fields; code validates times. **Replies: facts (times, dock, status) from translated templates** (`i18n/{en,hi,hi-Latn,pa}.json`); the LLM only writes the surrounding wording. Coordinators see English + the original text. Evals: per-language golden cases, script-match check, facts-match-tool-output check, LLM fluency judge |
| **Round 3 (27 Nov ~18:45)** | Squeeze → roadmap. **Coordinator-approved atomic SWAP** added (SHP1014↔SHP1013 demo). **React for both screens** (Streamlit only as an emergency fallback). **Terraform for all infra + class zip script for the agent** (CDK recorded as the alternative). **D4 = dedicated long-load lane, re-cut to 90-min slots**; normal loads may use it only when no long load needs it (flagged, never idle). **Allocator = OR-Tools CP-SAT (2 s) + greedy fallback**; objective: least waiting, then fewest misses, then fewest changes. Integrity and security fixes in `05-blueprint-v2.1-changes.md` |
| **Auth + RBAC (27 Nov 18:40)** | See `08-auth-rbac.md` (project: `11-auth-rbac.md`). Only drivers with an **active trip** may log in (a current booking is not required: SHP1012/SHP1016 must rebook; SHP1019 refused). Enforced by a Cognito **pre-auth Lambda** plus a re-check on every API call. Driver login: **phone + SMS OTP AND username + password** (both trip-gated). Staff dashboard: password + **SMS OTP MFA**. No self sign-up. Roles: driver, coordinator (per facility), shift_manager, admin + service roles. Deny-by-default `rbac.yaml` + CI route test; Postgres RLS on driver data. Local token issuer for local-first testing |
| **Exception tiers (approved 27 Nov ~18:35)** | **0 normal** (agent handles) · **1 book & inform** (auto-book on tap + FYI flag to coordinator) · **2 needs approval** (10-min system hold, one-tap approve/reject; timeout → tier 3) · **3 major escalation → human** (ticket + hand-off; live chat/callback/assisted booking only here). Code decides the tier (`config/exceptions.yaml`); the LLM safety flag can only escalate. The driver gets only a **"Request a call"** low-priority callback below tier 3 |
| **Human contact + assisted booking (27 Nov 18:45)** | See `09-human-assisted-booking.md` (project: `12-human-assisted-booking.md`). Driver reaches a human by **live chat (staff online) or callback request (offline)**; the agent auto-hands-over on escalation triggers; the agent is silent while a human owns the thread. **Assisted booking panel:** the LLM extracts details into an editable form → **the engine (rules + CP-SAT) ranks the top 3** → the LLM explains + drafts the driver message → staff choose (override reason if not #1) → same atomic booking transaction (`MANUAL_OVERRIDE`). **The LLM never ranks or picks slots.** Coordinator (own facility) and above may book; bumps and after-21:00 need shift_manager/admin. New metrics: recommendation acceptance rate, override reasons, extract accuracy, explanation faithfulness, time to book, callback SLA. New LOOPs 13 (human handover) and 14 (assisted booking) |
| **Round 4 (27 Nov ~19:00)** | All LLD §14 defaults accepted (O1–O9, O12–O15). **Bonus ML:** tiny ETA-slip risk model (logistic regression, synthetic history, buffer-only). **ROI:** the user will supply their own operations and agent figures; we build `scripts/roi.py` + `config/roi.yaml` to combine them with measured costs. **Demo:** live on AWS + recorded backup |
| **Driver login revised (27 Nov ~19:05)** | **Driver ID + booking code → SMS OTP** (primary) with a **password fallback**; replaces the phone-only OTP. The booking code is a **6-char trip code** (no look-alikes, per trip, sent by SMS at dispatch and on the trip sheet; the full ORD reference also accepted). It is *assumed*: the user didn't pick a format, only said the ORD reference isn't user-friendly. Cognito CUSTOM_AUTH Lambdas; the token is bound to that trip (fixes two-trip ambiguity); lockout after 5 failures |
| **PII + language (27 Nov 19:30)** | **Presidio** (framework) with our Indian custom recognizers + known-name recognizer + spaCy sm, running in the **gateway Lambda container image**. **Own language-ID model** (sklearn char n-gram: en/hi/hi-Latn/pa) after the script check. **Translation by the LLM**; IndicTrans2 and a fine-tuned PII model on the roadmap. ADR-012/014 |
| **Staff translation (27 Nov 19:35)** | Staff see the **English translation + original + language badge** wherever driver text appears. Staff replies are typed in English and auto-translated into the driver's language with a **two-version preview**; a send is blocked if numbers/times differ. Stored in `translated_text`; runs after PII masking |
| **UI (27 Nov 19:45)** | Base the UI on **PayNest's `web/`** (`github.com/aarushisinghalfde/paynest`; local `C:\Users\AARUSHI\Workspace\paynest\web`), improved: see `UI-SPEC.md`. Reuse the no-router app shell, theme module/Page frame, Tile/StatStrip/Panel/Bars/Table, River → tier flow, Waterfall, Trail with English, polling + Idempotency-Key, Simulate → scenario runner. Improve: Cognito login, mobile-first driver app with tap Hold/Confirm + countdown, Indic fonts, dock Gantt, approvals with swap before/after, assisted booking, translation everywhere, metrics/gates, calm theme, TypeScript, Playwright |
| **UI decisions (27 Nov 19:31)** | Deep teal header band; no mockups, straight to code from UI-SPEC |
| **Model comparison** | **Gemini 2.5 Flash (OpenRouter) vs Claude Haiku (Bedrock, ap-south-1)**, same golden set: quality, tool accuracy, p95 latency, cost per resolved case |
| **Terraform state** | **S3 bucket in ap-south-1 with native S3 lockfile** (`use_lockfile = true`), created by a small bootstrap step; works from laptop and CI |
| **Build env** | **The user's PC.** The user freed disk space, but at 27 Nov 17:30 the local Linux workspace still failed to start (needs about 17 GB free on the drive the Claude desktop app uses, probably C:; may need an app restart). Retry before building |
| **Repo** | `github.com/aarushisinghalfde/setuhaul-dock-saarthi` (private). Clone target `C:\Users\AARUSHI\Workspace\fde python`. **Blocked:** the GitHub connector isn't linked to the session yet, and the local device shell needs about 17 GB free disk. A bundle of 19 files (CLAUDE.md, docs/, data/) is ready to commit on branch `docs/planning-handoff`; ask before pushing. Note: `C:\Users\AARUSHI\Workspace\paynest` is a **different, unrelated project**. Do not use it |

**Assumed, not yet confirmed:**
- **Model:** OpenRouter Gemini 2.5 Flash vs GPT-4o-mini, compared on evals.
- **Hold:** short hold on pick, 3-minute expiry.
- **Database:** Neon Postgres, pooled.
- **History:** Upstash Redis.
- **Allocation:** greedy priority rules in YAML plus an FCFS baseline; CP-SAT is P2.
- **PII:** regex for Indian phone / vehicle registration / licence, with a Presidio fallback.
- **Language:** script detection.

## 6. Review findings accepted for Blueprint v2 (from R1/R2/R3)
1. **Seed overlap policy:** mark existing conflicting bookings as LEGACY (excluded from new-booking constraints) and raise data alerts. Enforce no-overlap for all new bookings.
2. **Slot model:** keep the slot grid. A booking claims k consecutive slots via `slot_claims(slot_id UNIQUE among active)`. Works on SQLite too, so the integrity test runs offline. Ask whether a slot already includes changeover.
3. **Replace transaction:** cancel the old booking before inserting the new one (the unique index can't be deferred). One live hold per shipment. Confirm only `WHERE status='HELD' AND expires_at > :now`. **Lazy expiry** inside every search, hold and confirm transaction, plus an EventBridge 1-minute sweeper.
4. **Injectable scenario clock** (data is from 4 Aug).
5. **Idempotency keys** `hold:{offer_id}` and `confirm:{hold_id}`, stored with the response. Dedupe fingerprint includes the last agent message ID, so a second legitimate "yes" isn't dropped.
6. **Batching:** only when contention is detected; reply immediately; the console approves; the client polls `/conversations/{id}/events` (push channel for nudges and expiries).
7. **Stages:** resolve the trip in the gateway (DRV004 and DRV007 each have two trips); re-offer is allowed after a failed hold; a new ETA is allowed at any stage; the LLM never moves stage gates; option IDs are opaque, server-minted and checked against the latest offer set.
8. **Drop the custom "driver-scope token".** Forward the verified Cognito token into `make_tools(token)`. Capacity is a Python package used by both the gateway and the agent; the API re-checks ownership and stage (treat the agent as untrusted).
9. **Security must-fixes:**
   - self-sign-up off;
   - `sub → driver_id` mapping table;
   - deny-by-default console RBAC (coordinator group);
   - loop / token / 20-second turn caps;
   - LLM-down fallback (deterministic option cards + ticket);
   - promise check: every time or status in a reply must come from that turn's tool results;
   - numeric guard gates (leaks = 0, PII in traces = 0, injection caught ≥95%);
   - kill switch;
   - CSP; tokens not in localStorage;
   - `gitleaks`; allowlist packaging;
   - insert-only audit role;
   - AWS Budgets at USD 5/10/20; OpenRouter key cap USD 5.
10. **Audit placement:** Postgres `audit_log` is the record of truth. **CloudWatch** JSON audit events plus Logs Insights queries and alarms form the graded "audit trail on AWS". LangSmith is for debugging and evals. One `request_id` across all three.
11. **Human-approval triggers** (deterministic): safety words (accident, injury, fatigue), penalties/compensation, regulated or emergency loads, contradictory data, failed confirmation (OM004), start after 21:00 (RULE005), bumping a confirmed booking, no feasible slot, driver silent after 2 nudges.
12. **Deliverables:** replace the 10 tech ADRs with the **brief's 13-decision register** (keep 3 tech ADRs: no-overlap, LLM never allocates, AgentCore). Add `audit/*.sql` with outputs; `scenarios/run.py` covering must-show items 1–6 ending in SHP1015 escalation and computing the 9 measures; an integrity test with a **negative control** (without the constraint, a double booking appears); a README with pinned versions.
13. **Schedule:**
    - Friday: walking skeleton (Cognito → gateway → AgentCore "hi"; 2-hour timebox, else run the agent in-process in FastAPI);
    - Sat 14:00 midpoint;
    - **feature freeze Sun 14:00**, then docs and deck;
    - teardown after grading.
14. **Verify:** the class Cognito pool is in **eu-north-1**. Check that AgentCore is available there, or move everything to one region.

**Facts verified on the web:**
- **App Runner is closed to new customers** (since 30 Apr 2026; AWS recommends ECS Express Mode).
- The Terraform AWS provider has `aws_bedrockagentcore_agent_runtime` and related resources, though zip/code configuration support had an open issue (#45040). Plan to use container-image (ECR) or zip depending on the provider version; verify.

## 7. Proposals awaiting the user's confirmation
**A. Web front end (my suggestion, since PayNest wasn't found):**
- **React (Vite) + TypeScript + Tailwind + shadcn/ui**, built to static files and served from **S3 (private) + CloudFront (Origin Access Control)**, deployed by Terraform.
- Local: `vite dev`, or the same build in docker-compose behind nginx.
- Two apps in one SPA:
  - mobile-first **driver chat** with tap-to-pick option cards;
  - **coordinator console**: dock timeline (Gantt), contention queue, tickets/hand-off records, data alerts, metrics.
- Auth via Cognito (Amplify Auth or oidc-client) using PKCE; tokens in memory.
- Fallback if time runs short: Streamlit (course), which the CTO reviewer recommended for speed.
- UI-skill item: use the built-in frontend-design skill (no install). Any GitHub UI MCP or skill must be security-vetted first.

**B. Hybrid slot model ("combination of all three"):**
1. **Fixed slot as shipped:** used for LEGACY seed bookings and any load whose unload + changeover fits one slot. Overruns are flagged as data alerts.
2. **Consecutive-slot claims:** the default for new bookings whose unload exceeds one slot (agent and console).
3. **Free-interval "squeeze":** coordinator-only, approved action from the console to use the idle tail of a slot (for example, early truck SHP1003, 45 minutes), checked by an interval-overlap guard.

All three share one occupancy check, so integrity holds.

**C. LangGraph stage graph:**
- Nodes: resolve_trip (in the gateway) → understand (next-best-action, structured output) → clarify (≤2) → offer (read tools + capacity search) → await_tap (interrupt) → hold/confirm (deterministic node from the tap) → done | escalate (human-in-the-loop interrupt).
- RAG node for policy questions ("can I unload after 9 PM?", "what's the no-show rule?").

**D. ~~RAG design~~ (DROPPED 27 Nov; see §5). Kept for the record only:**
- **Corpus:** facility rules, SOPs and a driver FAQ, partly synthetic, because the brief has few documents.
- **Retrieval:** small embedding model, vector store options compared:
  - pgvector in Neon (simplest; same database);
  - FAISS/Chroma locally;
  - OpenSearch Serverless (expensive).
- **Golden Q&A set** for RAGAS: faithfulness, answer relevancy, context precision and recall, plus MRR and hit@k.

## 8. Open questions to ask next (multiple choice, labelled course/also)
1. Confirm the front-end approach (React on S3 + CloudFront vs Streamlit fallback).
2. ~~Slot model / changeover~~ DECIDED.
3. ~~Vector store~~ RAG dropped.
4. Which two models to compare in evals (e.g. OpenRouter Gemini 2.5 Flash vs Bedrock Claude Haiku), now that `init_chat_model` supports both.
5. Solo or group? (Affects scope and the +1 teamwork mark.)
6. AWS region and account readiness (credits, Cognito pool in eu-north-1); Terraform state (local vs S3 backend).
7. **Build environment:** the cloud workspace in the old chat **could not install packages** (network off). Options:
   - connect a project folder on the user's PC via the Claude desktop app "Add folder" (for example `E:\FDE\docksaarthi`) so Claude runs the shell there;
   - or enable network access in settings (a new chat picks it up).
8. Presentation persona (Head of Operations?).

## 9. Next actions (in order)
1. Ask the open questions in §8 (a few at a time).
2. Write **Blueprint v2** (requirements P0/P1/P2, L1/L2 diagrams, data model + migrations, LangGraph graph, tools, RAG, guardrails matrix, evals plan, Terraform module layout, cost).
3. Write **LOOP/workflow files** (`docs/loops/`):
   - delay-report;
   - ask-only;
   - early-arrival;
   - contention-batch;
   - no-slot-escalation;
   - cancelled-shipment;
   - retry-dedupe;
   - policy-question (RAG);
   - plus `BUILD-LOOP.md`.
4. Write the **13-decision register** draft.
5. Run a second review round (architect + critic + CTO agents) on v2. Fix the findings. Present the **approval checklist**.
6. On approval: Friday-night walking skeleton, then slices S1 (capacity core + integrity test) → S2 (gateway/auth/dedupe/audit) → S3 (console) → S4 (agent v0 + failure collection) → S5 (agent v1 + evals + RAG + RAGAS) → S6 (web + Terraform deploy) → S7 (extras) → S8 (docs/deck), with a feature freeze Sun 14:00.

## 9b. START OF THE NEXT CHAT
1. Read **`PROGRESS.md`** (current status), this file and **`LINKS.md`**, then **`PRD.md`, `ADRs.md`, `IMPLEMENTATION-PLAN.md`, `eval-plan.md`**, then **`HLD.md` + `LLD.md`** (consolidated, living; keep them updated after every decision), then `06-approval-checklist.md`, `05-blueprint-v2.1-changes.md` (overrides v2), `04-solution-blueprint-v2.md`, `07-decision-register-draft.md`, `08-loops-all.md`, and the reviews R4/R5.
2. **Ask the user to approve the checklist** (multiple choice; unticked items become questions). **No code before approval.**
3. Resolve the blockers (status 27 Nov ~19:00):
   - **Repo (27 Nov 17:50):** the user cloned the empty repo to **`C:\\Users\\AARUSHI\\Workspace\\setuhaul-dock-saarthi`** (use this path, not `fde python`). Claude wrote the 40-file docs bundle into it (README, CLAUDE.md, .gitignore, docs/, data/). The files are **not yet committed**; the user commits and pushes the initial commit.
   - **GitHub connector:** `add_repo` still says "link your GitHub account". The user must link GitHub in claude.ai Settings → Connectors and grant the private repo `aarushisinghalfde/setuhaul-dock-saarthi`. Then clone, add the docs bundle on branch `docs/planning-handoff`, and ask before pushing.
   - **Local device shell** (target `C:\Users\AARUSHI\Workspace\fde python`, already granted in the old chat; re-request): disk space was freed. The latest error is *"Windows couldn't set aside the memory the environment needs"*. Fix: close apps or restart the PC; if it persists, increase the Windows paging file. Then retry `device_bash`.
   - Fallback: enable network for the cloud workspace (new chat picks it up) and build there.
4. The docs bundle for the repo (CLAUDE.md + docs/ + data/) must be rebuilt in the new chat from the project docs plus the re-attached data zip. The old chat's workspace is not shared.
5. On approval, start **S0 (walking skeleton)** per v2 §10, following `BUILD-LOOP.md`, and keep asking the user questions at every design fork.

## 10. Environment notes
- The user's PC (Windows) is linked via the Claude desktop app. Folder **`E:\FDE\Rec Trs`** (about 100 class transcripts, `YYYY-MM-DD - Title.txt`) was granted to the old chat; a new chat must request it again.
  - Other folders: `E:\FDE\{Agentic Core AWS Session, archive, assignment, Recording Transcripts, Recruitment Buddy, Sorted}`.
- The FDE Academy LMS (learn.fde.academy) is signed in, in the desktop app's **built-in browser**. Video lessons have a **"Transcript" button** whose drawer holds the full text (`.ant-drawer-content`). PDF lessons render as text in the page.
- Course: section 546852 (Week 14 materials), 552679 (Week 17). Lesson 2608334 / 2610206 = 24 Nov doubt session; 2610201 = 12 Nov MP2 Q&A; 2582285 = the project brief PDF.

## 9c. Build status and next steps (28 Nov 2026 ~09:30 IST)
- **Built locally, phase by phase** (tags `m0`–`m8`, squash commits on `main`); see `docs/PROGRESS.md` for what is verified
  versus written-but-unverified, and the as-built deviations that need the user's OK.
- **Not deployed.** The user's rule: build everything, stop before deploying resources. `infra/scripts/*` are dry-run by default.
- **Transfer:** git bundle `fde python/docksaarthi-v3.bundle`, built on top of the user's pushed initial commit `8f02828`
  (fetch → `merge --ff-only` → push; no force push). CI (phase-aware) runs on push.
- **Report:** `docs/BUILD-REPORT.md` has the evidence per deliverable and the open items.
- **Next:** (1) user pushes; (2) local run: `pip install -r requirements-dev.txt`, `pytest`, `docker compose up`, `npm run build`
  (first real run of FastAPI, LangGraph, Presidio, Postgres); (3) live LLM eval (`python -m evals.run --mode llm`, `evals/judge.py`);
  (4) on approval: bootstrap → plan → review → apply → secrets → agent → web; (5) readout deck with ROI figures.
