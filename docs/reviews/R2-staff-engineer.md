# R2: Staff Engineer review of Blueprint v1 (pre-code)

Stance: skeptical. Anything marked **[verified]** was checked read-only against `setuhaul_freight_operations.db`. As of Fri 27 Nov 14:00 IST; about 58 hours left.

## 1. Correctness holes

**1.1 The seed will not load [verified].** §3.3 loads the seed "unchanged" and also adds `EXCLUDE … occupies WITH &&`. With occupancy = start + unload, three pairs of active bookings already overlap:
- APT1002 and APT1004 on D2;
- APT1014A and APT1017 on D1;
- APT1007 and APT1014A on D1, once the changeover is added.

Adding the constraint will fail. Decide before S1: either flag these rows as legacy (excluded from the constraint and raised as a data alert), or fix them at load.

**1.2 The slot model contradicts itself [verified].**
- `appointments.slot_id` is NOT NULL with a foreign key, and `ux_active_appointment_per_slot` stays.
- Slots are a contiguous fixed grid: 60 minutes, 90 on D6, no gaps.
- A free-interval start such as 11:35 has no `slot_id`. It quietly changes the brief's rule that one slot holds one active booking.
- Unload plus changeover runs past 60 minutes for 11 of the 19 non-heavy shipments, so the overrun is the normal case.

**Cleanest model:** keep the grid as the unit of booking.
- A booking claims k = ceil((unload + changeover) / slot length) **consecutive** slots in `slot_claims(slot_id UNIQUE, appointment_id, shipment_id, expires_at)`.
- Starts stay on the grid ("12:00, D2"), which the warehouse can read.
- Capacity is the same as an EXCLUDE constraint on the grid, and there's no `btree_gist`.
- It runs on SQLite, so the integrity test can run here; this sandbox has no Postgres or network.

Ask: does a slot already include changeover? If it does, only 4 of the 19 need two slots.

**1.3 If you keep EXCLUDE:**
- It needs `btree_gist`.
- The constraint can't see `now()`, so expired holds keep blocking capacity until a sweeper runs, and nothing hosts a sweeper. Expire them lazily inside the hold transaction instead.
- Add `shipment_id WITH <>`. Without it, moving a booking from 11:00 to 11:30 on the same dock conflicts with the driver's own booking.

**1.4 Replacing the old appointment.** `ux_current_active_appointment_per_shipment` is a unique index, and Postgres can't defer it.
- Cancel the old row before inserting the new one.
- Add a partial unique index so a shipment has at most one live hold.
- Make confirm conditional (`WHERE status='HELD' AND expires_at > :now RETURNING`) so it can't race expiry.

**1.5 No clock.** The data is from August but `now()` is November. Hold expiry, stale ETAs and every replay test need one injectable scenario clock.

**1.6 Idempotency.** `hash(session, stage_version, slot)` changes if the stage advanced before a crash, so a retry gets a new key and runs twice. Use natural keys stored with the response: `hold:{offer_id}` and `confirm:{hold_id}`. `REQUESTED` duplicates the existing `PENDING_CONFIRMATION`.

**1.7 Dedupe drops real messages.** The "same text within 2 min" rule would drop a driver's second, legitimate "yes". Put the last agent message ID in the fingerprint.

**1.8 Batching and holds conflict.**
- Holding on pick is first-come-first-served, so the batch has nothing left to allocate.
- The driver can't wait 60 seconds: every call in the chain is synchronous, and it breaks M9.
- There's no push channel. Batch results, F8 nudges, the 30-minute expiry and "slot at risk" messages can't reach the driver.

Fix:
- Batch only when contention is detected.
- Reply straight away with "answer by 11:42".
- The console approves the batch.
- The client polls `/conversations/{id}/events`.

**1.9 The stage machine blocks its own paths.**
- HOLD and CONFIRM don't offer `find_slot_options`, so the re-offer in §4.3 can't happen.
- In HOLD, a driver can't report a new ETA ("30 min later").
- If the LLM's `next_action` moves the stage, the LLM controls the gate.
- IDENTIFY_TRIP conflicts with session = hash(sub + trip): the session needs a trip that hasn't been chosen yet. DRV004 and DRV007 each have two active trips **[verified]**. Resolve the trip in the gateway and define "in progress".

**1.10 option_id checks.** IDs should be opaque and server-minted, stored with a snapshot. On every use, check that the option belongs to the latest offer set, hasn't expired and is still feasible. "The second one" should come from a tap, not from the LLM guessing.

## 2. Interface and separation

The driver-scope token is a second auth scheme: minting, keys, audience, expiry and replay. It also exposes the Capacity API, including its coordinator routes, to the internet. Render cold starts on the agent-to-API hop break the 6-second p95 target.

- **Simpler:** forward the already-verified Cognito token into `make_tools(token)`, as the kiosk repo does. The API checks that the trip belongs to the token's `sub`.
- **Simplest:** bind only read tools to the LLM. Hold and confirm become gateway code, triggered by a tap or by an intent the code validates.

## 3. Failure modes and what's untestable

Failure modes:
- An OpenRouter timeout or 429 has no fallback (add a template reply plus a ticket).
- Cold starts on AgentCore and Render.
- If a response is lost, the retry may take a different LLM path.
- Two messages at once can race on `conversation_state`; serialise per session.
- A dock event can arrive after a hold (the re-check catches it; test that).

Untestable as planned:
- The Neon race test, from a sandbox with no network.
- "10 holds, one interval" misses partial overlap, self-replace and the expiry race.
- Nudges, which have no scheduler.
- Hinglish false confirmations slipping past the regex ("ho gaya").
- Locust without a stub LLM.

## 4. Remove and add

**Remove:**
- the 7-stage table;
- the custom token;
- Presidio and the LLM injection classifier (regex first, per the course);
- `REQUESTED` and the third-party email flow from P0;
- the EDF baseline;
- the `facility_config` table (use YAML);
- the React Gantt.

Also cut F12 to 3 guards and the golden set to about 20.

**Add:**
- the scenario clock;
- a seed-load decision;
- slot claims;
- lazy expiry;
- one hold per shipment;
- natural idempotency keys;
- trip resolution in the gateway;
- polling;
- an LLM fallback;
- per-session serialisation;
- confirmation text rendered from the DB row, which makes the promise check redundant.

## 5. Alternatives

| Component | Option | Label | Benefit | Drawback |
|---|---|---|---|---|
| No-overlap | Slot claims, UNIQUE slot_id | Recommended in course (brief's index) | Matches brief; offline SQLite tests | Grid-only starts |
| | EXCLUDE tstzrange | Also available | Off-grid starts | btree_gist; now() problem; seed fails |
| Writes | Tap → deterministic hold/confirm; LLM has no write tools | Recommended in course (10-31) | No false confirmations | Free-text "yes" mapping |
| | LLM write tools + HITL | Also available | Flexible | Prompt-dependent |
| Ordering | Preconditions inside write tools | Recommended in course (10-06) | Small, testable | Less explicit |
| | LangGraph checkpoints | Recommended in course (10-27; untaught) | Explicit flow | Learning time |
| | Stage table (plan) | Also available | Visual | Blocks re-offer |
| Identity | Forward Cognito token via `make_tools` | Recommended in course | One auth scheme | Token TTL vs long chats |
| | Custom scope token | Also available | Least privilege | New crypto |
| Contention | Batch on contention only, console approves | Also available | No waiting; HITL | Needs polling |
| | CP-SAT | Also available (P2) | Optimal | Install time |
| Console | Streamlit | Recommended in course (RP) | Hours to build | Plain |
| | React + shadcn | Also available | Polished | About a day |
| History | Redis | Recommended in course | Kiosk reuse | Extra service |
| | Postgres only | Also available (ADV) | One DB | Diverges from kiosk |

## 6. Prioritised changes

1. **Slot model:** grid with consecutive claims; confirm the changeover assumption.
2. **Seed load:** decide how to handle the overlaps and raise them as data alerts.
3. **Clock:** one scenario clock everywhere.
4. **Writes out of the LLM:** a tap goes to the gateway, then capacity code; confirmation text comes from the DB.
5. **Hold transaction:**
   - lazy expiry;
   - one hold per shipment;
   - conditional confirm;
   - cancel, then insert;
   - natural idempotency keys.
6. **Ordering:** preconditions instead of stages; resolve the trip in the gateway.
7. **Contention:** immediate reply, batch only on contention, console approval, polling.
8. **Identity:** forward the Cognito token instead of the custom one.
9. **Robustness:** fix the dedupe fingerprint; serialise sessions; add the LLM fallback.
10. **Integrity tests:** partial overlap, self-replace and the expiry race, on local SQLite.
11. **Cuts:** apply §4; build the console in Streamlit.
