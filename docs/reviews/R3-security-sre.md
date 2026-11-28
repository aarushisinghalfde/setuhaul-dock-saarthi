# R3: Security + SRE Review of Blueprint v1

Scope: `docs/architecture/02-solution-blueprint.md` vs course notes B, C, E. Due Sun 29 Nov 23:59 IST.
**Verdict: approve with changes.** Identity closed over tools, a DB exclusion constraint and stage gating are sound. The items marked **M** must be fixed before S2.

## 1. Threat model (STRIDE-lite)

| Surface | Threat | Gap | Fix |
|---|---|---|---|
| Driver app | I: XSS steals tokens from localStorage | Token storage not specified | CSP; access-token TTL ≤15 min; HttpOnly cookie via gateway (B §2) |
| Cognito | E: self-sign-up, user-writable `custom:driver_id` | Not stated | **M** Self-sign-up off; map `sub`→driver in the DB; only an admin changes groups |
| Gateway | E: driver calls `/console/*` | RBAC not specified | **M** Deny-by-default; group check per route; test driver→console = 403 |
| IAM user invoke | S: long-lived key leaks | Keys on an external host | Policy limited to the runtime + endpoint ARNs (B §1); prefer an execution role (§5); rotate |
| Driver-scope token | S/R: forgery, replay | Key, TTL and binding not defined | **M** Ed25519: gateway signs, Capacity API verifies; claims `sub, trip, session, turn, aud, exp≤5m, jti`; the agent holds no key |
| Tools → Capacity API | T/E: prompt injection; guessed `option_id` | Session-ownership check exists only in agent code | **M** Capacity API checks hold/option ownership and stage itself; treat the agent as untrusted |
| Confirm | T: confirm with no yes from the driver | Yes detection happens inside the agent | **M** Gateway detects yes in the raw text and issues a one-time `confirm_nonce`; confirm consumes it |
| Indirect injection | T: seed text fields, LLM-written ticket `summary` | Not covered | Tools return typed fields only; console shows LLM text as plain text (no stored XSS) |
| Cross-driver leak | I: Redis key taken from payload | Session ID travels in the payload | Derive keys from verified claims; output guard also blocks other drivers' phone numbers and vehicle registrations |
| Replay/duplicate | R: retried writes; a second legitimate "yes" | Dedupe would drop the second "yes" | `jti` single-use on writes; put `stage_version` in the message fingerprint |
| Abuse/spam | D: floods, token burn, loops | Only a 10/min limit | Limits stored in Redis; daily cap per driver; ≤6 tool iterations per turn; `max_tokens` |
| Neon | T: `audit_log` can be rewritten | Append-only by convention only | App role gets INSERT/SELECT only; separate migration role; TLS |
| Upstash | I: URL with password in logs | Not addressed | TLS; 24 h TTL; scrub URLs in logs |
| LangSmith | I: PII in tool outputs | Auto-tracing bypasses redaction | Redact at the tool-output boundary; anonymizer/`hide_inputs`; salted HMAC of `sub` |
| OpenRouter | I: data leaves to third parties | Not addressed | Send masked data only; no-training provider filter; key credit cap; note DPDP in readout (E §2) |
| Coordinator console | R: untracked override/bump | Who acted is unclear | Audit row with coordinator `sub` and a required reason |
| Zip/logs | I: secrets in zip, `VITE_*` vars, logs | `compress.py` excludes only `.env` | Allowlist packaging; `gitleaks` on repo and zip; private S3; scrub `Authorization` headers |

## 2. Guardrail matrix gaps

1. Tool-layer guards live in the agent. Mirror them in the Capacity API (the M items above).
2. No loop/budget guard. Add iteration, token and 20 s turn caps, ending in a fallback reply plus ticket.
3. No "LLM unavailable" row (§3).
4. The promise check covers only "booked". Extend it so every time in a reply must appear in that turn's tool results.
5. No numbers for the injection and PII guards. Add gates: injection caught ≥95%, cross-driver leak = 0, PII in traces = 0 (C §2).
6. The kill switch needs an owner and trigger: a gateway flag, flipped when errors exceed 20% or cost exceeds the cap.
7. "Regenerate" on a language mismatch: allow 1 retry, then reply in English. This prevents retry storms.

## 3. Reliability

- **Single points of failure:** Neon, OpenRouter, the AgentCore region, Upstash and the gateway. Postgres is the truth: if Redis is lost, rebuild context from `conversation_state`. LangSmith must fail open.
- **LLM outage:** OpenRouter `models` fallback (Gemini 2.5 Flash, then GPT-4o-mini), 15 s timeout. If both fail, the gateway shows deterministic option cards from the Capacity API ("graceful degradation", D; "plain-list fallback", E §1).
- **AgentCore cold start and idle timeout:** load the chain at import (B §2); send a warm-up "hi" before the demo; keep no state in process memory (idle timeout is about 15 min). Keep fallback B behind a flag.
- **Hold sweeper (critical):** the exclusion predicate counts `HELD` rows and cannot use `now()`, so an unswept expired hold **blocks the dock**. Fix with **lazy expiry**: every search, hold and confirm first expires stale holds in the same transaction. Add EventBridge Scheduler every 1 min calling `/internal/sweep`, which also drives the batch window. A host that sleeps cannot be the only sweeper.
- **DB connections:** use the Neon pooled endpoint with ≤5 connections per instance, retry once on wake-up, and bound the workers in the 50-way test.
- **Rollback:** versioned S3 zips (AgentCore Update, re-select 3.12); a Neon branch before each migration; Vercel instant rollback; pinned `prompt_version`.
- **Cost:** AWS Budgets alerts at USD 5/10/20; OpenRouter key cap of USD 5; tracing off or sampled for Locust runs; a cheap judge model.
- **Teardown (after grading; confirm the date with the mentor):** delete the runtime and endpoint, S3 zips, IAM user and keys, gateway, Scheduler and SSM parameters; set CloudWatch log retention to 14 days; revoke third-party keys.

## 4. Observability and audit placement

| Store | Holds | Role |
|---|---|---|
| Postgres `audit_log` | Every business state change: who, what, when, why, `request_id`, `trace_id` | System of record; console view |
| **CloudWatch** (gateway + AgentCore) | JSON `audit_event` mirror, tool calls (name, args hash, latency, result), auth failures, guard trips; Logs Insights queries; alarms | **The graded "audit trail on AWS" and log visibility.** Neon and LangSmith sit outside the account |
| CloudTrail | Config and IAM changes | Free change control |
| LangSmith | Redacted LLM trajectories, evals, dashboards | Debugging; short free-tier retention, so **not** the audit store |

One `request_id` is minted at the gateway and flows to AgentCore, LangSmith metadata, every log line and the audit row. This means the gateway must log to CloudWatch.

## 5. Hosting alternatives

| Choice | Label | Benefits | Drawbacks |
|---|---|---|---|
| AgentCore Runtime | Recommended in course | Graded; CloudWatch built in | Cold start; Python 3.12 pitfalls |
| **FastAPI on Lambda + HTTP API** | Also available | Execution role (no keys); CloudWatch; free tier; EventBridge | ~30 s timeout; cold start; no streaming |
| FastAPI on App Runner | Also available | Simple | [Closed to new customers](https://docs.aws.amazon.com/ja_jp/apprunner/latest/dg/apprunner-availability-change.html); AWS points to ECS Express Mode (ALB cost) |
| FastAPI on Render/Railway | Also available | Fastest deploy | Free tier sleeps; needs IAM keys; logs not in CloudWatch |
| **Neon** | Recommended in course (SD, notes A) | Free; pooler; branching | Auto-suspend; outside AWS account |
| Supabase | Also available (mentioned in course with caveats) | DB + auth + RLS | Auth overlaps Cognito; free projects pause |
| RDS | Also available | In-account | VPC setup; uses up credits |
| **Upstash** | Recommended in course | Taught; free; TLS | Command quota |
| ElastiCache | Also available | In-account | VPC-only; cost |
| AgentCore Memory | Also available (mentioned, not demoed) | Managed | Not taught; time risk |
| **Vercel** | Recommended in course (used in class demo) | Instant deploy and rollback | Not on AWS |
| Amplify / S3 + CloudFront | Also available | On AWS; cheap | More setup |

**Pick:** AgentCore + Lambda gateway + Neon (pooled) + Upstash + Vercel. Put Cognito, AgentCore and Lambda in **one region**: the class pool is in eu-north-1, so verify AgentCore is offered there or move the pool.

## 6. Risk register

| Risk | Probability | Impact | Mitigation |
|---|---|---|---|
| AgentCore quota/region block | M | H | Deploy a "hi" agent today; option B behind a flag |
| Expired holds block docks | H | H | Lazy expiry + Scheduler |
| Confirm without driver yes | M | H | `confirm_nonce`; eval: 100% of confirms preceded by yes |
| Cross-driver leak | L | H | Server-side ownership checks; eval = 0 |
| IAM or OpenRouter key leak | M | H | Execution role; gitleaks; caps; rotation |
| PII sent to LangSmith/OpenRouter | M | M | Tool-output redaction; provider filters |
| LLM outage during demo | L | H | Fallback model, then deterministic cards |
| Neon connection limits in race test | M | M | Pooler; bounded workers; warm-up |
| Cost runaway | M | M | Budgets; key cap; iteration cap |
| Audit trail not visible on AWS | M | H | CloudWatch mirror + saved queries |
| Resources left running after grading | M | M | Dated teardown checklist |
