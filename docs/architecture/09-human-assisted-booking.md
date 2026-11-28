# Exception tiers, human contact and assisted booking (decided 27 Nov 2026, ~18:45; tiers approved ~18:35)

> **As built (29 Nov 2026).** This document records the design as planned. Where the build differs, the current
> truth is in [ARCHITECTURE.md](../ARCHITECTURE.md) and the deviations table in [PROGRESS.md](../PROGRESS.md):
> - **Region and data:** AWS **ap-southeast-2 (Sydney)**, not ap-south-1; **Supabase Postgres**, not Neon; no Redis or
>   Upstash (history and state live in Postgres).
> - **Models:** **OpenRouter** Gemini 2.5 Flash (Claude Haiku backup); the Bedrock path stays in the code but was
>   blocked on the accounts used.
> - **Hosting:** the gateway Lambda serves the web app through API Gateway (CloudFront off); the agent runs on the
>   **AgentCore Runtime**, with an in-process fallback.


## 0. Exception tiers (APPROVED). The agent handles everything it safely can.
**Code decides the tier** (`capacity/exceptions.py`, rules in `config/exceptions.yaml`). **The LLM never sets a tier;** its safety flag can only escalate.

| Tier | Behaviour | Cases (brief p.9 boundaries + seed data) |
|---|---|---|
| **0: Normal** | Agent handles; driver tap books; no flag | Simple delay with a feasible slot (SHP1006); ask-only (THR011); status/on-time; policy question |
| **1: Book and inform** | Agent books on the driver's tap, then **FYI flag** to the facility coordinator (console feed, no action needed) | Same-day rebook after a missed or cancelled slot (SHP1012, SHP1016); LOW-confidence ETA booked with a buffer (SHP1013); early truck into a free earlier slot (SHP1003); normal load using the D4 lane; tight booking; duplicate absorbed (THR009) |
| **2: Needs approval** | Option offered; **system hold 10 min**; driver sees "pending coordinator approval"; **one-tap approve/reject** in the console; driver notified either way; on timeout the hold expires, the driver is told, and it escalates to tier 3 | Bump or swap of a CONFIRMED booking (SHP1014 vs SHP1013); start after 21:00 (RULE005); booking that moves another truck; third-party warehouse confirmation |
| **3: Major escalation → human** | Ticket + hand-off record; **only now:** live human chat, callback, assisted booking panel | No feasible slot (SHP1015); safety (accident, injury, fatigue); penalty/compensation; regulated/emergency load; contradictory data (DRV007 on 2 trucks, overweight booking); confirmation failure (OM004); 2 failed clarifications; silent after 2 nudges; model down with no options |

**Driver self-service contact:** a small **"Request a call"** option only, which creates a **low-priority callback ticket**. **Live human chat opens only at tier 3.**


## 1. Decisions
| Topic | Decision |
|---|---|
| Driver → human | **Tier 3 only:** live chat when staff are online, else callback. Below tier 3 the driver can only tap **"Request a call"** (low-priority callback ticket) |
| Who books on the driver's behalf | **coordinator (own facility), shift_manager, admin**. Bumps and starts after 21:00 still need shift_manager or admin |
| Recommendations | **The engine ranks, the LLM explains.** The capacity engine (feasibility rules + CP-SAT) picks and ranks the top 3. The LLM extracts details from the conversation or staff notes, explains the trade-offs and drafts the driver message. **The LLM never picks or ranks slots** (SD 12 Nov) |
| Booking | Staff select an engine option **or any other feasible slot**. Infeasible slots are blocked. **Book** runs the same atomic hold + confirm transaction as a driver tap (`booking_source = MANUAL_OVERRIDE`, which is already in the schema's CHECK). The driver gets a confirmation card |

## 2. Flows
### 2a. Driver asks for a human (LOOP 13)
```
Tier-3 escalation (code-classified), OR the driver taps "Request a call" (low-priority callback only)
  └─ gateway: staff online for this facility?
       ├─ yes → open HUMAN thread: transcript + trip context shown in console;
       │        thread.owner = staff; agent goes silent for this thread
       │        driver ⇄ staff chat (driver language; staff sees English + original)
       └─ no  → callback request: ticket {phone, preferred time, transcript}; driver told "Coordinator will call by HH:MM"
Thread ends: staff closes, or hands back to DockSaarthi ("return to assistant")
```

### 2b. Assisted booking panel (console, LOOP 14)
```
Staff open a TIER-3 ticket/thread (or a tier-2 item they reject and want to re-plan) → "Assisted booking"
 1. Extract  [LLM, structured output] conversation/notes → form {eta, confidence, range_end, latest_finish, constraints, language, reason}
 2. Review   [staff] edit / confirm form fields (all editable; code validates times)
 3. Recommend[engine] feasibility + CP-SAT → top 3 options (+ all other feasible slots), reasons, others_moved, needs_approval
 4. Explain  [LLM] plain-language explanation per option + draft driver message (driver language); placeholders filled by code
 5. Decide   [staff] select an option (or another feasible slot) + optional note; override reason required if not the #1 pick
 6. Book     [code] atomic hold→confirm (same txn as a driver tap); old appointment replaced; audit; CloudWatch event
 7. Notify   driver gets confirmation card (in-app; SMS if offline, P1)
```


## Staff translation (decided 27 Nov 19:35)
- **Everywhere staff see driver text** (tickets, live threads, FYI flags, approvals, hand-off records, assisted-booking panel, audit view): show the **English translation** + the **original** + the detected language badge (en/hi/hi-Latn/pa) + a "machine translation" label. A toggle shows the original first.
- **Staff → driver:** staff type in English; the system translates into the driver's language. **Staff see a preview (both versions) before sending.** Times, docks and numbers are carried as placeholders/verbatim, and a check fails the send if any number or time differs between the original and the translation.
- **Storage:** `chat_messages.translated_text`, `translation_lang`, `translation_model` (stored once, reused). Translation runs **after PII masking**; tokens stay tokens.
- **Evals:** translation fidelity judge (rubric) on a labelled set; numbers/times preserved = 100% (code check).

## 3. Data additions
- `conversation_threads`: add `mode` ∈ {AGENT, HUMAN}, `owner_staff_sub`, `handover_reason`.
- `callback_requests` (thread, phone, preferred window, status, assigned_staff).
- `assisted_bookings` (thread, form_json, engine_options_json, llm_explanation_ref, chosen_slot, rank_of_choice, override_reason, staff_sub, appointment_id, request_id).
- `staff_presence` (staff_sub, facility, online_until): heartbeat from the console.

## 4. RBAC additions (`rbac.yaml`)
| Capability | driver | coordinator | shift_manager | admin | agent |
|---|---|---|---|---|---|
| Request human / callback | ✅ own | — | — | — | auto-handover only |
| Take thread, chat with driver | — | facility | all | all | ❌ |
| Assisted booking (normal) | — | facility | all | all | ❌ |
| Assisted booking needing approval (bump, after 21:00) | — | ❌ | ✅ | ✅ | ❌ |

## 5. Guards
- The LLM output in Extract is a **proposal**: every field is shown to staff, and times are validated by code.
- The LLM sees only the thread's own data and the engine's options. Explanations use **placeholders** filled by code (no free-text times or docks).
- Infeasible slots can't be submitted (the server re-checks feasibility in the booking transaction).
- **Booking idempotency key:** `assist:{assisted_booking_id}`.
- **Thread lock:** while `mode = HUMAN`, the agent never replies. **Two staff can't own one thread** (optimistic lock).
- **Audit:** recommendation, explanation version, staff choice, override reason.

## 6. Metrics and evals (new)
- **Tier distribution** (0/1/2/3 share), **approval turnaround** (tier 2), **tier-classification accuracy** on the labelled golden set (code rules vs expected tier).
- **Recommendation acceptance rate:** staff chose the engine's #1 / any top 3 / other.
- **Override reasons**, grouped by taxonomy, feed back into the scoring weights.
- **Extract accuracy** against a labelled set (field-level precision and recall: ETA, latest finish, constraints).
- **Explanation faithfulness** against the engine output (RAGAS faithfulness with engine JSON as context).
- **Time to book** (thread opened → confirmed) vs fully automated cases.
- **Callback SLA** (requested → called).

## 7. Demo script (fits the must-show list)
- **SHP1015** (no reefer slot) → the agent escalates → coordinator takes the thread → assisted booking shows no feasible slot today → the shift manager books the next-morning D5 slot with a reason. Shows escalation + human-in-the-loop.
- **THR010** (ambiguous trip) → the driver asks for a human → the coordinator chats in Hindi/English → extract → engine options → book.
