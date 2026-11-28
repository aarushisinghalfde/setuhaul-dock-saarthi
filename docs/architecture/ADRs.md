# Architecture Decision Records (compact; one section per ADR)

> **As built (29 Nov 2026).** This document records the design as planned. Where the build differs, the current
> truth is in [ARCHITECTURE.md](../ARCHITECTURE.md) and the deviations table in [PROGRESS.md](../PROGRESS.md):
> - **Region and data:** AWS **ap-southeast-2 (Sydney)**, not ap-south-1; **Supabase Postgres**, not Neon; no Redis or
>   Upstash (history and state live in Postgres).
> - **Models:** **OpenRouter** Gemini 2.5 Flash (Claude Haiku backup); the Bedrock path stays in the code but was
>   blocked on the accounts used.
> - **Hosting:** the gateway Lambda serves the web app through API Gateway (CloudFront off); the agent runs on the
>   **AgentCore Runtime**, with an in-process fallback.


Format: Context · Options · Decision · Justification · Trade-offs · Consequences. Status: **Accepted (pending final approval gate)** unless noted.

## ADR-001: The LLM never allocates; the deterministic capacity engine decides
- **Context:** The brief (p.3, p.9): the agent never decides capacity or ranking. Many rules interact.
- **Options:** (a) LLM chooses; (b) LLM ranks engine options; (c) engine decides, LLM talks/explains.
- **Decision:** (c).
- **Justification:** Correctness, auditability, testability.
- **Trade-offs:** Less "AI magic"; more code.
- **Consequences:** All capacity logic sits in `capacity/` with no LLM imports. Agent tools are read-only.

## ADR-002: Slot-claims model with DB uniqueness (instead of a Postgres EXCLUDE on free intervals)
- **Context:** The brief says "one slot = one booking"; 70–75 min loads; seed overlaps.
- **Options:** EXCLUDE/tstzrange; fixed slots only; **claims (single/consecutive) + unique index**; squeeze.
- **Decision:** Claims + `ux_one_active_claim_per_slot`. D4 re-gridded to 90 min. Squeeze dropped.
- **Justification:** Provable, readable for the warehouse, works on any DB.
- **Trade-offs:** Some idle tail minutes.
- **Consequences:** Legacy seed conflicts flagged. Race test + negative control.

## ADR-003: Hold on tap (180 s), system hold 10 min; writes only from taps
- **Options:** Hold all shown; no hold; hold on pick.
- **Decision:** Hold on pick, via tap.
- **Justification:** Scarce capacity isn't locked by browsing; the LLM has no write tools.
- **Consequences:** Lazy expiry + sweeper. Re-offer on `SLOT_TAKEN`.

## ADR-004: CP-SAT allocator + greedy fallback + D4 long-load lane
- **Options:** FCFS; greedy rules; CP-SAT; OptaPlanner.
- **Decision (revised after brief check):** build **greedy + transparent score first** as the baseline; adopt **CP-SAT (2 s, greedy fallback)** only if the replay shows a measurable gain in waiting, misses or changes (brief p.10: "move to constraint programming only if you can explain why"). D4 dedicated to long loads, with spillover.
- **Justification:** User's "optimal, minimal waiting"; the brief's further reading.
- **Trade-offs:** Solver complexity.
- **Consequences:** Replay comparison; the objective is stated in plain words.

## ADR-005: Exception tiers 0–3 decided in code
- **Context:** Humans only for big escalations (user); brief p.9 boundaries.
- **Decision:** `exceptions.yaml` rules. The LLM safety flag can only escalate.
- **Consequences:** Tier accuracy eval at 100%. Tier-2 approvals and tier-3 hand-off.

## ADR-006: LangChain + LangGraph agent on AgentCore (zip deploy)
- **Options:** Strands; plain loop; LangGraph; agent in Lambda.
- **Decision:** LangGraph (sequence in code), AgentCore runtime (Python 3.12), zip → S3 via script.
- **Justification:** Enforced stage order.
- **Trade-offs:** One non-Terraform deploy step.
- **Consequences:** In-Lambda fallback flag if AgentCore blocks.

## ADR-007: No RAG
- **Context:** All facts are structured rows. A vector store only helps for searchable free-text knowledge.
- **Decision:** SQL tools only. Policy answers come from `facility_rules`.
- **Consequences:** Faithfulness is evaluated against tool output, with no retrieval metrics.

## ADR-008: Model layer via `init_chat_model`; Gemini 2.5 Flash (primary) vs Claude Haiku (secondary/judge)
- **Options:** LiteLLM; `init_chat_model`; single provider.
- **Decision:** `init_chat_model` + config. Our own fallback.
- **Trade-offs:** No built-in cost tracking (we compute it from usage).
- **Consequences:** Model comparison table.

## ADR-009: Auth: driver ID + booking code → SMS OTP (password fallback); staff password + MFA; 4 roles; RLS
- **Decision:** Cognito CUSTOM_AUTH with the trip gate; deny-by-default RBAC; facility scope; Postgres RLS.
- **Trade-offs:** Custom auth Lambdas; SMS sandbox limits for the demo.
- **Consequences:** Local token issuer for local-first tests.

## ADR-010: Hosting: Lambda + API Gateway (warmers), React on S3 + CloudFront, Terraform (S3 state), ap-south-1
- **Context:** App Runner is closed to new customers. Mumbai has AgentCore Runtime.
- **Decision:** As stated. Neon + Upstash external.
- **Trade-offs:** Cold starts (mitigated); external DB outside the AWS account.
- **Consequences:** CloudWatch audit events for the "audit on AWS" requirement.

## ADR-011: Multi-language with code-filled facts
- **Decision:** Profile language + script auto-switch. Templates carry the facts; the LLM writes the wording around placeholders.
- **Consequences:** The output guard rejects free digits/times. Languages: en/hi/hi-Latn/pa.

## ADR-012: PII: minimisation + Presidio with our Indian custom recognizers, in the gateway Lambda container
- **Status:** Accepted 27 Nov 19:30.
- **Options:** regex only; Presidio on Lambda (container); Presidio on EC2; separate PII Lambda; fine-tuned own PII model (roadmap: too heavy for the timeline).
- **Why Lambda container:** free tier, no server to patch, CloudWatch; cold start covered by warmers. EC2 rejected (cost, patching, single server).
- **Decision:** Tools return no PII. Mask driver input before the LLM and telemetry. Raw text only in the DB.
- **Consequences:** PII leak gate = 0.

## ADR-014: Own language-ID model; LLM for translation
- **Context:** Detect language deterministically, no LLM call per turn. Script rules can't tell romanised Hinglish from English.
- **Options:** script rules only; pretrained fastText LID; **own char n-gram classifier**; own translation model (IndicTrans2 on GPU).
- **Decision:** script rules as a fast first check, then **our own sklearn char n-gram classifier** (en/hi/hi-Latn/pa, <1 MB, in the gateway). **Translation by the existing LLM**; facts always come from i18n templates. IndicTrans2 on the roadmap.
- **Consequences:** model trained on seeded + hand-written samples (labelled as such); accuracy + confusion-matrix eval (L13); bonus-ML story alongside the ETA-slip model.

## ADR-013: Local-first development and clean git history
- **Decision:** All slices pass local gates (docker-compose) before cloud. Conventional Commits, feature branches, squash merges, ask before push.

---
## Decisions taken during the build (28 Nov 2026)

## ADR-015: Holds and slot claims in new tables; the brief's 18 tables stay untouched
- **Context:** LLD §2 planned to ALTER `appointments` (HELD/EXPIRED statuses, hold columns). The seed's own unique index covers active appointment statuses.
- **Decision:** `holds` (driver/system/staff, expiry) and `slot_claims` (unique active claim per slot, with `block_start`/`tail_end`) are separate. Only confirmed or pending bookings become `appointments` rows with existing statuses.
- **Consequences:** minimal schema change; both unique indexes (ours and the seed's) protect against double booking; the race test and negative control prove it.

## ADR-016: Part-way slot starts, overflow-only changeover, 30-min D4 buffer (the 10-min unload overflow is superseded by ADR-021)
- **Context:** the user asked for minimum waiting; turnover measured at 8–13 min; seed SHP1009 overruns D4 to 12:25.
- **Decision:** a truck may start inside a free slot (start = max(slot start, ETA + buffer + gate-to-dock, previous tail)); the unload may run ≤ 10 min past the block when the next slot is free (flagged *tight*); D4 gets a 30-min buffer slot 12:00–12:30, then 90-min lane slots.
- **Trade-offs:** slots no longer start only on the hour; the console shows real starts (e.g. 12:10).

## ADR-017: Greedy + repair is the default allocator (ADR-004 applied)
- **Context:** plain priority-first greedy left SHP1012 (must leave by 13:30) unserved; FCFS served it.
- **Decision:** after the priority pass, up to 3 repair passes move an unserved truck first and keep the plan only if strictly better (fewer unserved high-priority, then fewer unserved, then lower priority-weighted wait). CP-SAT stays optional until a replay shows a gain.
- **Evidence:** `results/replay.json`: CRITICAL wait 55 → 0 min, priority-weighted wait −38% (seed); 33 vs 32 served and 0 vs 1 high-priority unserved (35-truck spike).

## ADR-018: Plain CSS variables instead of Tailwind + shadcn
- **Decision:** one stylesheet with shared design tokens and a small TSX kit.
- **Justification:** fewer dependencies and build risk; identical look; dark mode via `prefers-color-scheme`.

## ADR-019: Demo mode replays recorded engine output
- **Decision:** `scripts/export_mock_fixtures.py` records real service-layer responses on a fresh seed; the SPA's demo mode (`VITE_MOCK=1`) replays them with a small state machine.
- **Justification:** the UI can be shown and tested without a backend, and its data is never invented. Playwright runs against it.

## ADR-020: Evidence files are written to `RESULTS_DIR`
- **Decision:** tests write to a temp dir; only deliberate evidence runs update the tracked `results/`.
- **Justification:** tests never dirty the repo; the committed evidence is one consistent snapshot.

## ADR-021: Changeover counted once after the unload; the unload must fit its block (supersedes part of ADR-016)
- **Context (28 Nov 17:14):** the user asked whether the 10-min break was counted twice. It is added once (`tail = unload end + 10`). However, the same number was reused twice: the unload itself could run 10 min past its block with the changeover added on top (so the next truck slipped by up to 20 min), and capacity-reduction events added a flat +10. In addition, `SLOT_OVERRUN` flagged 7 seed bookings that are 60-min unloads in 60-min slots.
- **Decision (user, 28 Nov):**
  - Plan "door time" the way a human planner does: unload + one turnaround (8–13 min measured, 10 configured).
  - The changeover may spill into a free next slot, flagged *tight*.
  - `unload_overflow_min = 0`: a longer unload takes another slot.
  - `reduced_capacity_factor = 1.25`: a capacity cut slows the unload proportionally.
  - `SLOT_OVERRUN` is raised only when the unload itself exceeds the slot (4 real overruns).
- **Roadmap (recorded, not built):**
  - no changeover for the first truck of the day or after an idle gap;
  - reefer pre-cool time;
  - faster same-carrier back-to-back unloads;
  - per-load unload estimates at the cautious end.
- **Evidence:** `tests/test_capacity.py::test_changeover_counted_once_and_unload_must_fit` and `::test_changeover_spill_is_not_an_overrun_alert`.

## ADR-022: Driver agent released to AgentCore with the gateway; in-process fallback (ADR-006 applied)
- **Decision:**
  - Every version tag runs `scripts/deploy_agentcore.py`. It builds a zip for arm64 / Python 3.12, with sklearn pinned to the version that trained the models, then uploads it to S3. It then creates or updates `docksaarthi_agent`, waits for READY, writes the ARN to SSM, and smoke-pings the runtime (models + DB, no writes).
  - The gateway invokes the runtime with a session ID of 33+ characters per trip and a 20 s timeout.
  - On any error the same turn runs in-process. Fingerprint dedupe means a turn that already completed on AgentCore returns its earlier reply.
  - `agent_mode = inprocess` is the kill switch.
- **PII:** Presidio stays in the gateway. Its spans travel in the payload, so the zip carries no spaCy and stays under the 250 MB limit.
- **IAM:**
  - The gateway may invoke `docksaarthi_agent-*` only.
  - The release role may:
    - upload `agent/*`;
    - create, update, get and invoke that runtime;
    - pass its role to AgentCore only;
    - write the one SSM parameter.
- **Trade-off:** one extra network hop per turn, which the latency gate watches. A broken agent release never takes chat down.


## ADR-023: As-built hosting and providers (29 Nov 2026)
- **Context:**
  - Bedrock model access was blocked on both AWS accounts (account verification; then a use-case form and quota);
  - the verified account is region-locked to Sydney by organisation policy;
  - CloudFront awaited account verification.
- **Decision:**
  - deploy everything in **ap-southeast-2**;
  - **Supabase Postgres** (Sydney); **OpenRouter** (Gemini 2.5 Flash primary, Claude Haiku backup);
  - the gateway serves the SPA through API Gateway;
  - the agent runs on the **AgentCore Runtime** (`AGENT_MODE=agentcore`) with an in-process fallback;
  - Terraform from the laptop, code from CI (OIDC).
- **Consequences:**
  - model and host are config switches (`config/models.yaml`, runtime flags, `AGENT_MODE`, `enable_cloudfront`), so
    Bedrock and CloudFront can be switched on without code changes once access is granted;
  - no Redis: conversation state and history live in Postgres.
