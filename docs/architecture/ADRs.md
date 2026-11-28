# Architecture Decision Records (compact; one section per ADR)

Format: Context · Options · Decision · Justification · Trade-offs · Consequences. Status: **Accepted (pending final approval gate)** unless noted.

## ADR-001: The LLM never allocates; the deterministic capacity engine decides
- **Context:** The brief (p.3, p.9) and the mentor (negative marks if AI picks the slot). Many rules interact.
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

## ADR-006: LangChain + LangGraph agent on AgentCore (class zip deploy)
- **Options:** Strands; plain loop; LangGraph; agent in Lambda.
- **Decision:** LangGraph (sequence in code), AgentCore runtime (Python 3.12), zip → S3 via script.
- **Justification:** Course alignment; enforced order.
- **Trade-offs:** One non-Terraform deploy step.
- **Consequences:** In-Lambda fallback flag if AgentCore blocks.

## ADR-007: No RAG
- **Context:** All facts are structured rows. The PayNest template says a vector store is only for searchable knowledge.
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
- **Options:** regex only; Presidio on Lambda (container); Presidio on EC2; separate PII Lambda; fine-tuned own PII model (the mentor's "best" approach, roadmap: too heavy for the timeline).
- **Why Lambda container:** free tier, no server to patch, CloudWatch; cold start covered by warmers. EC2 rejected (cost, patching, single server).
- **Decision:** Tools return no PII. Mask driver input before the LLM and telemetry. Raw text only in the DB.
- **Consequences:** PII leak gate = 0.

## ADR-014: Own language-ID model; LLM for translation
- **Context:** Mentor: detect language deterministically, no LLM call per turn. Script rules can't tell romanised Hinglish from English.
- **Options:** script rules only; pretrained fastText LID; **own char n-gram classifier**; own translation model (IndicTrans2 on GPU).
- **Decision:** script rules as a fast first check, then **our own sklearn char n-gram classifier** (en/hi/hi-Latn/pa, <1 MB, in the gateway). **Translation by the existing LLM**; facts always come from i18n templates. IndicTrans2 on the roadmap.
- **Consequences:** model trained on seeded + hand-written samples (labelled as such); accuracy + confusion-matrix eval (L13); bonus-ML story alongside the ETA-slip model.

## ADR-013: Local-first development and clean git history
- **Decision:** All slices pass local gates (docker-compose) before cloud. Conventional Commits, feature branches, squash merges, ask before push.
