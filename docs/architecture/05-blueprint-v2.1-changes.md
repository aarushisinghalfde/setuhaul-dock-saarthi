# Blueprint v2.1: Changes after review round 2 (R4 CTO, R5 Staff/Security) and the user's decisions of 27 Nov ~18:30

This file **overrides** `04-solution-blueprint-v2.md` where they differ.

## A. User decisions (27 Nov)
| # | Decision |
|---|---|
| A1 | **Squeeze → roadmap.** It could double-book (R5: SHP1003 squeezes 08:50 and frees 09:00 for someone else). |
| A2 | **Coordinator-approved SWAP added.** The system proposes, the coordinator taps Approve, and the DB swaps both bookings' slot claims in one transaction. Both drivers are notified and the swap is audited. Demo: SHP1014 (CRITICAL) takes D2 11:00; SHP1013 (NORMAL, LOW-confidence ETA) moves to the next feasible slot ≥ its planning ETA. |
| A3 | **React for both screens** (driver chat + console) on S3 + CloudFront. Streamlit only as an emergency console fallback. |
| A4 | **Terraform for all infra; the agent deploys via the class zip method** (`compress.py` → S3 → runtime create/update, scripted). CDK (`aws-cdk-lib/aws-bedrockagentcore`) is recorded as the alternative we considered (one IaC tool only). |
| A5 | **Dedicated long-load lane: D4.** D4 is re-cut from 60- to **90-min slots** (fits 70–75 min unload + 10 min changeover in one slot). Long loads (unload > 60 min) get D4 first. Normal loads use D1/D2/D3 first and may use a D4 slot **only if no known long load needs it** (by current planning ETAs over the horizon). Lane use by a normal load is flagged, not blocked. No idle D4 slot while a compatible truck waits. |
| A6 | **Allocator = OR-Tools CP-SAT** with a 2-second time limit and a deterministic **greedy fallback** (priority, then planning ETA, then request time). Objective, in plain words: *least total waiting, then fewest missed appointments, then fewest changes to promises already given; lane dock reserved for long loads.* The replay compares CP-SAT vs greedy vs FCFS. |
| A7 | Earlier: lane auto-proposal is **superseded** by A5 (a permanently dedicated lane plus optimiser spillover). |

## B. Integrity fixes (from R4/R5; not optional)
1. **Overlap is defined on unload intervals; changeover is a planning buffer.** A "tight" booking adds a 10-min start buffer to the *next* truck's planning ETA. It never creates an overlap. The race test asserts: (a) ≤1 active claim per slot; (b) no overlapping *unload* intervals per dock.
2. **Seed claims** are created by the same rule at load time. Collisions → `is_legacy=1` + data alert (never silently dropped). CRITICAL SHP1009 on D4 12:00 is handled by the legacy flag, and D4's re-cut starts after the last legacy booking. **D4 re-gridding applies to new slots from the as-of time.**
3. **Expiry frees claims** in the same transaction (`appointments`→EXPIRED and `slot_claims.active=false`). The 1-min EventBridge sweep does the same. Lazy expiry runs first in every search, hold, confirm, swap and allocate.
4. **Confirm and swap order:**
   - `SELECT … FOR UPDATE` the hold and the current appointment;
   - deactivate the old claims;
   - cancel the old appointment (`is_current=0`);
   - promote the hold and activate its claims;
   - write audit;
   - commit.

   Swap: lock both appointments in id order, then exchange claims in one transaction.
5. **Approved contention allocations reserve capacity:** each allocated driver gets a **system HELD** (TTL 10 min) on their slot plus a push via `/events`.
6. **One clock:** a `scenario_clock` row in the DB (mode: `real` | `pinned`, offset). Every process reads it through `capacity.clock`.
7. **Dedupe (THR009):** writes happen only by tap, with idempotency keys. Text messages are deduped by (driver, trip, normalised text) within 120 s, *or* by the same external ID. The duplicate in THR009 now dedupes.
8. **Loop 05 grid fix:** options are always on the slot grid. SHP1014's real options: D2 12:00, D4 (lane, 90-min grid) or D6 12:30 if the weight and rules allow (heavy dock only for loads over 25 t, so D6 is excluded for SHP1014). The demo figure is recomputed by the allocator; no times are hard-coded in docs.

## C. Security fixes (from R5)
1. **API only via CloudFront:**
   - API Gateway accepts requests only with a CloudFront secret header (rotated, held in SSM);
   - a **Cognito JWT authorizer** on public routes;
   - the default execute-api endpoint is blocked by authorizer + header check.
2. **SPA routing:** a CloudFront Function rewrites only non-`/api/*` paths to `/index.html` (no global 403/404 → index mapping), so API 403s stay visible.
3. **Agent → internal read API:** separate routes with **AWS_IAM auth** (AgentCore execution role) **plus** the forwarded driver JWT. The gateway checks that the trip belongs to `sub`.
4. **Facts via placeholders:**
   - the LLM writes wording with placeholders (`{{SLOT_TIME}}`, `{{DOCK}}`, `{{STATUS}}`);
   - code fills them from tool results and i18n templates (en/hi/hi-Latn/pa);
   - the output guard rejects any digits or time in the LLM's text outside placeholders. This works in any script.
5. **Safety lexicon:**
   - normalise with NFKC and fold spelling variants (en/hi/hi-Latn/pa);
   - an LLM "safety_flag" can only **escalate**, never de-escalate.
6. **SPA tokens:** Cognito PKCE; tokens kept in memory; refresh through Cognito; CSP headers via a CloudFront response-headers policy.

## D. Latency and cost budget
| Step | Budget |
|---|---|
| Gateway auth + context | ≤300 ms |
| Primary model (understand + respond) | 8 s timeout |
| Fallback model | 6 s timeout |
| Turn cap | **25 s** (API Gateway limit 30 s) |
| Then | Deterministic template reply + ticket |
| CP-SAT | 2 s cap, then greedy |
| Target p95 first reply | < 6 s |

## E. Brief's 9 measures: definitions and targets
| Measure | Definition (unit) | Target / evidence |
|---|---|---|
| Time to usable outcome | First driver message → options shown or ticket (s, turns) | p95 < 60 s / ≤3 turns, from `run.py` |
| Share resolved without takeover | Cases ending CONFIRMED or answered ÷ all cases | Report (no invented baseline) |
| Conflicting/duplicate allocations | Race test + replay overlaps | **0** |
| Options later infeasible | Taps rejected at re-validation ÷ taps | Report; every rejection re-offered |
| No-slot escalations handled | Tickets with complete hand-off ÷ no-slot cases | 100% |
| Avg driver waiting after rescheduling | Planned dock-in − planning ETA (replay, min) | CP-SAT < greedy < FCFS |
| Slot utilisation | Used dock-minutes ÷ open dock-minutes (replay) | Report per policy |
| Priority-policy violations | Allocations contradicting the stated order | **0** |
| Driver clarification turns | Questions per resolved case | Median ≤ 2 |

## F. Must-show map (brief p.5) → loops and scenario cases
| Must-show | Loop | Case |
|---|---|---|
| 1 Delay report + clarifying questions | 01 | THR003, THR002 |
| 2 Driver asks for later options and compares them | 02 | THR011 |
| 3 Several requests against one facility schedule | 05 | SHP1006/1012/1013/1014 |
| 4 ≥2 requests compete for the same capacity | 05 + race test | D2 11:00 contention, swap |
| 5 Option changes or disappears mid-chat | 01 (re-offer) | Synthetic mid-chat loss |
| 6 Ends in escalation | 06 | SHP1015 (reefer, D5 maintenance) |
| 7 (opt.) Scheduling tool re-plans after an ETA update or gate-in | 05 / D8 / 15 | SHP1002 in progress + SHP1003 early + SHP1004 & SHP1006 late (brief p.7 seeds) |

## G. Scope cuts (solo), applied in this order if behind schedule
1. P1 extras (proactive message, Telegram, third-party email).
2. Model comparison: drop to one model.
3. Punjabi: drop to templates only, no golden cases.
4. Console extras (metrics tab → LangSmith links).
5. EventBridge warmers.

**Never cut:**
- auth + trip gate;
- race test + negative control;
- idempotency;
- SHP1015 escalation;
- `run.py` + measures;
- failure stories;
- deliverables D1/D2/D6;
- AgentCore.

## H. New loop
`12-cancelled-shipment` (THR012/SHP1019): the trip gate sees CANCELLED, so the driver gets a polite refusal plus the dispatch contact, no scheduling is possible, and it's audited.
