# R4: CTO and grader review, round 2 (Blueprint v2 + loops)

As of Fri 27 Nov 18:00 IST. About 34 productive hours left, solo, no code, **build environment still blocked** (HANDOFF §5).

## 1. Verdict
**Approve with changes.** The core is right: slot_claims, the legacy flag, the two-part ranking, tap-only writes and deterministic triggers. But scope grew since R1, and two integrity claims contradict each other. Fix §6 items 1–4 before the gate.

## 2. R1 findings
- **Resolved:**
  - seed overlap, the status CHECK, demote-before-promote;
  - score split; options = slot_ids;
  - approval triggers;
  - regex PII and injection checks;
  - alerts reuse the audit SQL;
  - negative control; pinned versions; freeze; the capacity package.
- **Partial:**
  - 13-decision register (mapped, not drafted);
  - `run.py` (the measures are undefined);
  - the Friday start (S0 only; the audit SQL isn't on Friday);
  - optional tool (re-sequence after an ETA update or gate-in not explicit);
  - cost (no coordinator-minutes baseline);
  - persona (5 audiences);
  - teardown (missing);
  - model comparison (Bedrock added).
- **Open or worse:**
  - services: about 9 → about 15;
  - React kept, and the console grew to 8 features plus a toggle and squeeze;
  - the live contention tick still needs console approval;
  - D2 and D6 are still all after the freeze.

**New defects:**
- **Tight vs no-overlap:** §4.1.5 lets changeover spill into the next slot, but §4.4 asserts zero overlap in `v_occupancy`. The race test fails on your own design. Define overlap on unload intervals or on claims.
- **Squeeze** bypasses the unique index. Its application check can race, so "the DB rejects any double booking" becomes false. Cut it, or take `pg_advisory_xact_lock(dock)`.
- **Timeouts:** 15 s primary + secondary + tools exceeds the 20 s turn cap, and API Gateway's limit is about 30 s.
- **Tools route via API Gateway → Lambda "internal API"**: an extra hop and a public route. Use read-only DB access in the runtime, scoped by the verified token.
- **Contention waits for a human,** which hurts two brief measures. Auto-apply; only a bump of a CONFIRMED booking needs approval.
- **Missing loop:** cancelled-shipment.

## 3. Mark gaps
- **D1:** no facts / estimates / assumptions / unknowns split, and no "what the snapshot can't tell". Each of the 11 defects needs a query, its output **and an action**. Listing alerts without acting is MP1's "insight without action" criticism.
- **9 measures:** absent from §2.4. "Driver waiting" and "utilisation" need simulated gate-in/dock-in timestamps. "Options later infeasible" = re-validation failures at tap time.
- **D4:** no map from items 1–7 → case → loop → transcript.
- **Mentor signals:**
  - cost vs coordinator minutes;
  - a rendered L1/L2 diagram;
  - failure stories named as hypotheses up front (24-Nov on-time bug, THR009, invented time, DRV004 cross-trip).
- **RAGAS without RAG** is weak. A code check (cited `rule_id` ∈ tool output) plus a judge is stronger.

## 4. Solo scope check
**S0–S6 as written is not feasible.**
- **S0:** Terraform + AgentCore provider gap in 2 h.
- **S4:** 4 languages + evals + model comparison in 6 h.
- **S5:** React app + console + PKCE + CloudFront in 5 h.
- **D1** has no slot at all.

With the cuts below, it is feasible.

**Cut list, in order:**
1. P1 extras.
2. Upstash, warmers and the EventBridge tick. Use Postgres history and run contention in-process.
3. Squeeze → roadmap.
4. Lane toggle → a replay flag.
5. React → Streamlit. **Mandatory** if S0 isn't green by Fri 23:59 or S2 slips past Sat 16:00.
6. Bedrock → a second OpenRouter model, or a v0/v1-only scorecard.
7. Punjabi → templates only.
8. Console → Gantt, tickets, alerts, metrics.
9. CSP, gitleaks, kill switch → runbook.
10. Live contention → replay only.

**Never cut:**
- Cognito, the trip gate and the `sub` mapping;
- slot_claims + the race test + the negative control;
- tap-only writes and idempotency (THR009);
- the SHP1015 hand-off;
- `run.py` with the 9 measures;
- 3–4 failure→eval→guard stories;
- D1 SQL, D2, D6 and the deck;
- AgentCore or the documented fallback;
- CloudWatch audit events;
- Hindi and Hinglish.

## 5. Decisions challenged
| Decision | Option | Label | Benefit | Drawback |
|---|---|---|---|---|
| Front end | **Streamlit, 2 pages, against the hosted API** | Recommended in course | About 3 h, plotly Gantt | Plain look; needs a host for a URL |
| | React on S3 + CloudFront | Also available | Polish | 6–10 h solo; not graded |
| Punjabi | **Templates + script detection** | Also available | Cheap inclusiveness | Gurmukhi safety wording unreviewed |
| | Full parity | Also available | Complete | Lexicon and judges for 1 of 15 drivers |
| Lane toggle | **Replay flag** | Recommended in course | Wins the optional-tool comparison | No live demo |
| Squeeze | **Roadmap** | Recommended in course | Keeps the DB guarantee literal | Loses early-arrival nuance |
| | Advisory lock | Also available | Demo depth | More race tests |
| IaC | **Terraform for Cognito, API, SSM, logs, budgets; AgentCore via the class zip flow** | Recommended in course | Proven (Py 3.12, `/ping`) | Two deploy methods |
| | All Terraform | Also available | One tool | Provider gap #45040 |
| Region | ap-south-1 | Also available | One region | Verify Bedrock model access in S0 |
| Persona | **Head of Ops deck + planner page** | Recommended in course | Focus | Others go to the appendix |

## 6. Top 8 changes before the gate
1. **Unblock the build environment by 19:30** (cloud workspace with network, or the disk fix) and link GitHub.
2. **Fix the integrity statements:** the tight-overlap definition, squeeze cut or locked, and a one-line guarantee.
3. **Add §2.5 "Brief measures":** definition, source, target, computation and a coordinator-minutes baseline.
4. **Add the must-show map** and the cancelled-shipment loop. Contention auto-applies except bumps.
5. **Apply cuts 1–5,** with the Streamlit switch trigger written in.
6. **Re-plan:**
   - Fri: S0 + seed load + `audit/*.sql`;
   - Sat 14:00 gate (race test and API tests green);
   - D2/D6 drafted as evidence lands.
7. **Turn each data alert into an action,** and draft the 13-decision register now.
8. **Latency budget:** 8 s primary model, 20 s turn cap. Tools read the DB directly. Teardown goes in the README.
