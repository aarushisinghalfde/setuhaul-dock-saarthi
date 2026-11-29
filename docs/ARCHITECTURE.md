# DockSaarthi architecture

One page for reviewers. Detail lives in [HLD](architecture/HLD.md), [LLD](architecture/LLD.md) and
[ADRs](architecture/ADRs.md). The brief's 13 decisions are in [02-decision-register.md](02-decision-register.md).

## 1. The problem in one line
280–360 loads a day across 6 facilities and 32 docks, with no GPS. When a driver is late, a coordinator
re-plans by phone, and during a spike ten drivers can be promised the same slot. DockSaarthi answers the driver
in seconds and **proves** capacity stays correct under contention.

## 2. System context
```mermaid
flowchart LR
  D[Driver<br/>mobile web, en/hi/Hinglish/pa] -->|HTTPS| G
  S[Coordinator / shift manager / admin<br/>operations console] -->|HTTPS| G
  subgraph AWS [AWS ap-southeast-2]
    APIGW[API Gateway HTTP API] --> G[Gateway Lambda<br/>FastAPI + agent + engine]
    COG[Cognito<br/>trip-code + staff sign-in] -.JWT.-> G
    SSM[SSM Parameter Store<br/>secrets] -.-> G
    EB[EventBridge Scheduler<br/>hold expiry, contention tick] --> G
    G --> CW[CloudWatch<br/>JSON logs, audit events, alarms]
  end
  G --> PG[(Supabase Postgres)]
  G --> LLM[OpenRouter<br/>Gemini 2.5 Flash, backup Claude Haiku]
  G --> GEO[Geoapify truck routing<br/>optional]
  G --> LS[LangSmith traces]
```

## 3. One driver turn
```mermaid
flowchart TD
  M[Driver message] --> A[Auth: JWT bound to one trip<br/>RBAC deny-by-default]
  A --> P[Guard input: PII masking (Presidio), injection check,<br/>dedupe/idempotency, language ID]
  P --> U[Understand<br/>LLM structured output + rule parser second opinion]
  U --> E[Re-plan ETA<br/>driver ETA vs route ETA, slip-risk buffer]
  E --> F[Engine: feasible blocks<br/>dock fit, events, rules, changeover]
  F --> R[Rank: transparent score<br/>wait, extra slots, approval, idle time]
  R --> C[Decision confidence 0-100<br/>+ exception tier from code]
  C -->|T0/T1| O[Offer up to 3 cards<br/>localized facts from templates]
  C -->|T2| AP[Coordinator approval<br/>10-min hold]
  C -->|T3| T[Ticket + hand-off record<br/>agent goes silent]
  O --> H[Driver taps Hold → Confirm<br/>atomic claim, unique index]
```
- **The LLM never picks a slot.** It returns typed fields: intent, ETA, reason and a safety flag. Every time,
  dock and status in a reply comes from that turn's engine output (a promise check).
- **Exception tiers** (`config/exceptions.yaml`):
  - T0 normal;
  - T1 book and inform;
  - T2 one-tap approval;
  - T3 human, for safety, penalties, no feasible slot, contradictory data, a failed warehouse confirmation,
    after 21:00, bumping a confirmed booking, or a silent driver.
- **Decision confidence** (`config/confidence.yaml`) is a score built from evidence penalties, not the model's
  own confidence. Bands: ≥80 auto, ≥60 FYI, ≥40 approval, <40 human.

## 4. Capacity integrity (the core proof)
- A booking claims one or more consecutive **slot claims**. A **partial unique index** on active claims means
  two transactions can never both win a slot.
- **Hold → Confirm:**
  - one live hold per shipment;
  - confirm only `WHERE status='HELD' AND expires_at > now`;
  - lazy expiry inside every transaction, plus a 1-minute sweeper.
- **Changeover:** 10 minutes, once, after the unload. A slot means dock time, not unload time.
- **Contention:** requests in the same window are batched and allocated by greedy + repair, or by CP-SAT (2 s
  cap) with greedy as the fallback.
- **Proof:**
  - a 50-way race on one slot gives exactly 1 winner and 0 double claims, on SQLite and on Postgres;
  - a **negative control** (the index removed) shows that a double booking does appear without it;
  - the integrity queries in `scripts/evidence.py` must all return no rows.

## 5. Data and the planted problems
The client's 4 Aug 2026 snapshot has 18 tables. Our migrations add holds, claims, tickets, conversations,
audit, turn logs, test runs and location snapshots. The data audit found 11 classes of bad data, among them:
- overweight dock bookings;
- unloads longer than their slot;
- dock breakdowns not reflected in slots;
- one driver on two trucks at once;
- mislabelled ETA sources;
- failed warehouse emails.

Each is shown in the console's **Data alerts** with how it is guarded at runtime. The snapshot is never rewritten.

## 6. Security and privacy
- **Sign-in:**
  - drivers sign in only with an **active trip** (Cognito CUSTOM_AUTH: driver ID + trip code), and the token is
    bound to that trip;
  - staff use passwords and are scoped per facility;
  - self sign-up is off.
- **Access control:** RBAC is deny-by-default (`config/rbac.yaml`) and tested in CI for every route. IDs never
  come from the model.
- **Privacy:**
  - PII is masked before the model and before traces;
  - drivers never see other drivers' data;
  - staff see the original text plus an English translation.
- **Operations:**
  - secrets live only in SSM; CI uses GitHub OIDC (no AWS keys);
  - a secret scan runs on every push;
  - AWS Budgets alerts fire at USD 5/10/20, and a kill switch exists.

## 7. Observability and evaluation
- **Logs and traces:**
  - one `request_id` across the gateway, agent, audit log and LangSmith;
  - JSON logs in CloudWatch with tracebacks;
  - an error-rate alarm.
- **Per-turn trace in the console:** the original text and its translation, what was understood (by model or
  rules), PII spans, confidence and reasons, options with reasons, the reply, timing per step, and cost.
- **Metrics:** the brief's 9 measures live, plus pass/fail gates and history from every test run.
- **Evals:**
  - golden sets in 4 languages and a hard set;
  - model comparison (quality, p50/p95, cost per case);
  - LLM-as-judge with rubrics;
  - a scenario run, a dummy-data system check, and portal CSV test runs through the real pipeline.

## 8. Key choices (see ADRs)
| Choice | Why |
|---|---|
| Deterministic engine, LLM only for language | Mentors' rule; integrity has to be provable, not probable |
| Unique-index claims over application locks | The database enforces it, even under concurrency or bugs |
| Lambda + API Gateway + Supabase | Pay-per-use for a pilot; Postgres for transactions and indexes |
| OpenRouter (Gemini Flash primary) | Bedrock was blocked by account verification. Models are config-switchable (`config/models.yaml`, runtime flags) |
| Agent in-process, AgentCore prepared | AgentCore runtime + role exist; switched by `AGENT_MODE` once deployed (ADR-022) |
| Terraform from the laptop, image deploys from CI | Infrastructure changes are reviewed by a person; code ships on every push |

## 9. Console decision pipeline
```mermaid
flowchart TD
  CR[Control room timeline] -->|click shipment block| SH[Shipment side panel]
  SH --> AP[Open approvals]
  SH --> TK[Open tickets]
  AP --> D1[Approve / reject with mandatory reason]
  TK --> T0[Take ticket]
  T0 --> AN[Agent analysis card<br/>LLM understanding + engine evidence]
  AN --> D2[Decision: approve suggested slot OR callback]
  D2 -->|approve| BK[Assist booking: hold -> confirm (audited)]
  D2 -->|callback| CB[Ticket status CALLBACK + human mode]
  BK --> RS[Ticket RESOLVED + driver update]
  CB --> RS
  RS --> NT[Notifications center<br/>FYI + data alerts]
```

- The coordinator sees one place to act: shipment panel -> approvals/tickets.
- Every decision writes an audit reason and keeps the hand-off context visible.
- Notifications combine FYI (tier-1 auto-book updates) and data alerts so operational signal is not lost.

## 10. Detailed processing pipeline
```mermaid
sequenceDiagram
  participant D as Driver UI
  participant G as Gateway API
  participant A as Agent pipeline
  participant E as Engine
  participant C as Console UI
  participant DB as Postgres/SQLite

  D->>G: message / location / hold / confirm
  G->>A: validate token + RBAC + idempotency
  A->>A: PII masking + injection guard + language detect
  A->>A: LLM understand + rule parser cross-check
  A->>E: request feasibility/ranking with ETA facts
  E->>DB: holds/claims/approvals/tickets (transactional)
  E-->>A: options + reasons + tier + confidence signals
  A-->>G: localized reply + offer cards + escalation metadata
  G->>DB: conversation + turn trace + audit log
  G-->>D: response/events

  Note over C,G: Coordinator opens ticket/shipment panel
  C->>G: approvals/tickets/decision endpoints
  G->>DB: enforce role, facility scope, mandatory reason
  G-->>C: analysis + status + notification updates
```

- **PII masking/redaction:** applied before model calls and before traces are persisted, so raw sensitive content does not leak into telemetry.
- **Evaluation hooks:** turns, confidence bands, model-call metadata, ticket outcomes, and audit actions are logged for replay/evals/metrics.
- **Decision clarity:** every approval/reject/callback is explicit, reasoned, and auditable; ticket analysis combines LLM understanding with deterministic engine evidence.
