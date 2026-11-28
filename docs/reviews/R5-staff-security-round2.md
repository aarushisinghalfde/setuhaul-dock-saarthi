# R5: Staff + Security/SRE review, round 2 (Blueprint v2)

**[v]** means I checked it read-only against the seed DB. Fri 27 Nov.

## 1. Verdict
**Approve with changes. Close §6 items 1–5 before S1 ends.** The structure is now right: taps are the only writes, the token is forwarded, the trip is resolved in the gateway, routing is code, and drivers poll. But "guaranteed slot" still breaks through squeeze, "tight", seed-row claims and lazy expiry, and THR009 dedupe fails.

## 2. R2/R3 must-fix status
- **Resolved:**
  - R2-4 writes out of the LLM;
  - R2-6 trip resolved in the gateway, but "in-progress" is undefined: DRV003 and DRV006 also have 2 trips [v];
  - R2-8 token forwarding;
  - R3 sign-up off, `sub` mapping, RBAC, audit role, CloudWatch mirror, loop caps;
  - R3 scope token and nonce, superseded by the confirm tap.
- **Partial:**
  - R2-1 slots: squeeze and "tight" bring the overlap back;
  - R2-2 seed: rows are flagged, but how they get claims isn't said;
  - R2-3 clock: not shared across processes, and frozen;
  - R2-5 hold: expiry leaves claims active, confirm order is ambiguous, self-replace is blocked;
  - R2-7 contention: the allocation isn't reserved;
  - R2-9 the fingerprint fails THR009;
  - R2-10 tests lack expiry-race, squeeze and seed cases;
  - R3 ownership on the internal API.
- **Open (R3):** CSP, no-training provider filter, gitleaks, teardown, Neon branch before migrations, kill-switch trigger.

## 3. Correctness holes
1. **Squeeze breaks the guarantee.**
   - **Problem:** squeeze claims sit outside the unique index, so only check-then-insert protects them, and normal holds never check intervals. In Loop 04, SHP1003 squeezes D1 at 08:50 and stays to 09:45 (with changeover). It frees SLOT-JAI-002, so a normal 09:00 hold then succeeds.
   - **Fix:** a squeeze also claims every slot it touches, and claims take `pg_advisory_xact_lock(dock)`. Or cut squeeze.
2. **"Tight" contradicts the §4.4 invariant [v].**
   - **Problem:** 9 of 21 shipments are tight and 4 are CONSECUTIVE (SHP1002/1005/1009/1014). The `v_occupancy` "no overlap" check fails by design and on the seed (APT1007→APT1014A). The +10 buffer only shifts the next truck's ETA, so the dock still slips 10 minutes per tight slot.
   - **Fix:** check the invariant on [start, start+unload); keep "tight" as a ranking penalty and record the changeover assumption.
3. **Seed claims [v].**
   - **Problem:** with claims by the rule, SLOT-JAI-005 (APT1014A/1017) and -016 (APT1002/1004) collide. With one claim per booking, SLOT-JAI-047 is offered while CRITICAL SHP1009 unloads until 12:15.
   - **Fix:** claims by the rule + `ON CONFLICT DO NOTHING` + a data alert per skip.
4. **Lazy expiry.**
   - **Problem:** it updates `appointments` only, so claims stay active and the dock stays blocked. A global UPDATE run by 50 racers can also deadlock.
   - **Fix:** one CTE that expires holds and their claims, per dock, in a fixed order.
5. **Confirm.**
   - **Problem:** promoting while the old row still has `is_current=1` violates the unique index.
   - **Fix:** lock with `FOR UPDATE … hold_expires_at > :clock_now`, then cancel the old row and its claims, then promote. Insert HELD rows with `is_current=0`. In P0, filter out options that overlap the driver's own claims (self-replace).
6. **Contention [v].**
   - **Problem:** an approved allocation is only an offer, so another driver can hold it first. Loop 05's "D2/D4 ~11:30" is also off-grid: SHP1014 (21 t, over the D1/D3 maximum) needs 2 slots, so the earliest is D2 12:00 or D6 12:30. Its current D1 booking is overweight.
   - **Fix:** approval creates system holds (TTL ≥ 10 min), with a timeout for when the coordinator doesn't approve.
7. **Offers:** set a TTL. Clamp the LLM's `earliest` to at least the planning ETA, and re-check against the current ETA, not the snapshot.
8. **Dedupe [v].**
   - **Problem:** MSG015 (wa-9009, 09:35:02) follows the agent's MSG002, so its `last_agent_msg_id` differs and it is not deduped.
   - **Fix:** use (driver, trip, normalised text) within 5 minutes; text no longer writes, so a repeated "yes" is safe to drop.
9. **Clock:** store the offset in the DB, pass `:clock_now` everywhere, and lint out `now()`.
10. **Rules [v]:** RULE006 is GGN's, so filter by the trip's facility. Define whether DEVT003 (CAPACITY_REDUCTION) blocks the dock.

## 4. Security gaps
- **SPA:** CSP; 15 min access tokens; refresh rotation; LLM text rendered as plain text.
- **CloudFront → API GW:**
  - `execute-api` bypasses CloudFront: add an origin-secret header and stage throttling;
  - `/api/*` needs CachingDisabled and AllViewerExceptHostHeader;
  - SPA `custom_error_response` turns API 403s into index.html, which breaks the RBAC test: use a CloudFront Function.
- **Lambda → AgentCore:** scope IAM to the runtime and endpoint ARNs; hide the bearer token from LangSmith and the logs.
- **Agent → internal API:**
  - it's public: put `/internal/*` behind AWS_IAM for the AgentCore role, carry the driver token in a separate header, and verify both;
  - rate-limit per token;
  - system events (ticks, nudges) pass facts in and call no tools;
  - send `load_context` in the payload, which helps p95.
- **Output guard:**
  - it fails open on Devanagari/Gurmukhi digits, "साढ़े ग्यारह" and "dopahar 12 baje";
  - use placeholders (`{{T1}}`) that code fills in, and reject any digit or time word the LLM writes;
  - add a booking-claim lexicon ("ho gaya", "pakka", "ਬੁੱਕ ਹੋ ਗਿਆ");
  - define how hi-Latn is told apart from en.
- **Safety lexicon:**
  - NFC normalisation; strip ZWJ;
  - Roman and native variants (takkar/टक्कर/ਟੱਕਰ, haadsa, chot/ਸੱਟ, thak/ਥੱਕ, aag/ਅੱਗ);
  - OR it with an LLM flag that can only escalate;
  - get a native-speaker review, or state the limitation.

## 5. Infra feasibility and parity
- **AgentCore in Mumbai:** the Runtime is available there ([regions](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/agentcore-regions.html)).
- **Terraform zip deploy:** `code_configuration` support was an open request ([#45040](https://github.com/hashicorp/terraform-provider-aws/issues/45040)). Without it you need an arm64 ECR image, a problem given the disk risk. Decide in S0.
- **Cold starts:** a new session gets a cold microVM, so warmers don't help drivers.
- **Lambda limits:** API GW has a 29 s cap, and Lambda freezes Mangum background tasks.
- **Data residency:** Haiku probably runs through a cross-region profile (note it under DPDP).
- **Terraform state:** it holds SSM secrets and the Cognito passwords. Use `value_wo` and an encrypted bucket.
- **Local parity gaps:**
  - JWT issuer: use a test JWKS, and refuse `AUTH_MODE=local` in the cloud;
  - PgBouncer in transaction mode;
  - a scheduler container;
  - the agent invoke path;
  - CloudFront path and header behaviour.

## 6. Prioritised changes
1. Squeeze claims the slots it touches + per-dock lock (or cut squeeze).
2. Invariant on the unload interval; "tight" as a penalty only.
3. Seed claims by rule + alerts; test that SLOT-JAI-047 is never offered.
4. Expiry deactivates claims; confirm = lock, cancel, promote.
5. DB-stored clock; `:clock_now` everywhere.
6. Allocations become system holds; fix Loop 05.
7. Text-window dedupe; define "in-progress trip".
8. AWS_IAM on `/internal/*`; origin secret; CloudFront Function; CSP.
9. Placeholder output guard; normalised lexicon + escalate-only flag.
10. S0 proves the runtime packaging, role invoke, JWKS and PgBouncer parity.
