# Progress tracker

**Updated:** Sun 29 Nov 2026, 02:00 IST · **Deadline:** Sun 29 Nov 2026, 23:59 IST

## Status
| Field | Status |
|---|---|
| **Phase** | Built, deployed and live on AWS ap-southeast-2 (Sydney). Final testing and submission tidy-up |
| **Live** | https://xvgvesw11e.execute-api.ap-southeast-2.amazonaws.com (`/driver`, `/console`, `/api/health`) |
| **Release** | Every push to `main`: checks (pytest, Postgres smoke + system check, web build, Terraform validate, secret scan) → image → DB migrations → Lambda roll → smoke test |
| **Data** | Supabase Postgres (Sydney), seeded with the 4 Aug 2026 snapshot plus the synthetic Mumbai sites (6 facilities / 32 docks) |

## Verified
| Area | Evidence |
|---|---|
| Capacity integrity | 50-way race: 1 winner, 0 double claims (SQLite + Postgres, CI and live check); the negative control double-books without the index; integrity queries are empty |
| Scenario run | Must-show 1–7, ends in the SHP1015 escalation; 0 conflicts, 0 priority-policy violations (`results/scenario_run.json`) |
| System check (Postgres, CI) | Normal day + 35-truck spike in 4 languages: every truck gets an outcome (booked / approved / ticket); tier-3 tickets carry a hand-off; 8 edge cases pass; turn p95 ≤ 10 s |
| Live agent (Sydney) | p50 / p95 turn time 2.7 s / 3.7 s; 96% understood by the model; about $0.0006 per turn |
| Models | Gemini 2.5 Flash 27/28 on the golden set (p50 1.2 s); language ID 95.3% held-out; ETA-slip AUC 0.726 vs 0.593 baseline |
| Console live | Control room Gantt, FYI, Approvals, Tickets (Take / reply with translation / Close), Conversations with per-turn trace, Data alerts |
| Security | Cognito trip-bound driver sign-in, deny-by-default RBAC (CI route test), PII masked before the model, secrets in SSM, GitHub OIDC (no AWS keys) |

## Open (in order)
1. **Metrics tab:** returns 500 live; the same code works locally against the Sydney DB. Response made JSON-safe, per-section isolation added, and tracebacks now reach CloudWatch. Confirm from the next traceback.
2. Live traffic + portal test runs: `scripts/live_feed.py`, CSV uploads (`evals/samples/portal_test_*.csv`), `scripts/e2e_live.py`.
3. Model comparison incl. Claude Haiku via OpenRouter (`evals/run.py --compare`) + judge, published to Metrics.
4. Optional: AgentCore runtime (`AGENTCORE_ENABLED=true`, `agent_mode=agentcore`; OpenRouter works from AgentCore); Geoapify key for real truck routes.
5. Run `docker compose up --build` once on a clean machine (README Option A).
6. Change the demo passwords; client readout; demo recording.

## As-built deviations from the original plan
| Plan | As built | Why |
|---|---|---|
| AWS ap-south-1 (Mumbai) | ap-southeast-2 (Sydney) | The account used is region-locked to Sydney by organisation policy |
| Bedrock Claude Haiku | OpenRouter Gemini 2.5 Flash, backup Claude Haiku via OpenRouter | Bedrock model access was not available on the accounts; models are config-switchable |
| Agent on AgentCore | Agent in-process in the gateway Lambda; AgentCore role, bucket and deploy script ready | Same code either way (`AGENT_MODE`); in-process keeps the demo reliable |
| S3 + CloudFront for the web app | The gateway serves the web app through API Gateway | CloudFront awaited account verification; switchable with `enable_cloudfront` |
| ALTER `appointments` | The brief's 18 tables are untouched; new `holds` + `slot_claims` tables | Minimal schema change; the seed's unique index keeps working |
| Changeover overflow | 10 min once after the unload, no overflow; `SLOT_OVERRUN` only when the unload itself exceeds the slot | Simpler and matches the measured turnover |
| Fixed 250 km ETA assumption | Driver-shared location → truck-route ETA (or a labelled estimate); plan on the later of route vs driver ETA | Realistic distances per driver |
| Pass / fail on each case | Decision confidence 0–100 → auto / FYI / approval / human | Uncertain cases are routed to people, not failed |
| Greedy baseline | Greedy + up to 3 transparent repair passes; CP-SAT for batches | Plain greedy left a deadline truck unserved |
| UI: Tailwind + shadcn | Plain CSS variables + a small TSX kit | Fewer dependencies |
