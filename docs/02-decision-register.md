# Decision Register: the brief's 13 decisions (draft v1)

Each row gives the **answer**, the **reason** and the **evidence** the brief asks for. Evidence marked ⏳ is produced during the build (the path is where it will live). Evidence marked ✅ exists now.

## UNDERSTAND

### D1. What must we collect before showing useful options?
- **Answer:** only facts the backend cannot know:
  1. a usable ETA (time or range) with confidence;
  2. the latest acceptable finish or gate-out, if the driver has a downstream commitment;
  3. which trip, if the driver has two in progress;
  4. for a breakdown, whether the 90 minutes is repair time or total delay.

  Everything else is **looked up**: shipment, load, dock type and weight, current appointment, priority, check-in state and facility rules. Maximum 2 clarifying questions, then escalate.
- **Reason:** asking for backend facts wastes the driver's time; trusting the driver over backend facts makes wrong promises (brief p.3).
- **Evidence:**
  - ⏳ `scenarios/transcripts/D1-{THR002,THR003,THR011}.md` (three chats with the fields asked);
  - ✅ seed: THR002 asks "1:30 = gate-out or start?"; THR003 asks "one hour = 11:00 or more?".

### D2. How does a conversation link to the right driver, shipment and appointment?
- **Answer:**
  - Cognito `sub` → `driver_accounts.driver_id` (never from the message or the LLM);
  - the gateway lists the driver's in-progress trips: one trip → bound; two → trip chips with a likely-trip hint;
  - thread key = `sha256(sub + trip)`;
  - tools are closed over (driver, trip) and take no ID arguments.
- **Reason:** one driver can hold two shipments (DRV004: SHP1004 + SHP1020; DRV007: SHP1007 + SHP1016).
- **Evidence:**
  - ⏳ `scenarios/transcripts/D2-THR010.md` + message→rows trace;
  - ✅ query: DRV004 is already in the yard with SHP1004 (gate-in 09:25), so the 09:31 "late by 45 min" points to SHP1020.

### D3. How do we set the revised ETA and show how sure it is?
- **Answer:** the ETA rule:

  | Driver gives | Recorded ETA | Confidence | Planning ETA (used for feasibility) |
  |---|---|---|---|
  | Exact time ("reach 11:10") | that time | HIGH | ETA |
  | Delay only ("late by one hour") | Ask once. If unanswered, original or current slot + delay | LOW | ETA + 30 min |
  | Range ("12:30–13:00") | late end | MEDIUM | late end + 15 min |
  | Breakdown, repair unknown | none (clarify) | — | not planned until a time is given |

  Every update becomes a row in `eta_updates` (source, confidence, raw text). The driver sees "planning on ~HH:MM".
- **Reason:** repair time ≠ arrival time; there is no GPS, so the driver's word plus confidence is the best signal.
- **Evidence:**
  - ⏳ `evals/eta_rule_cases.md`, the rule applied to THR003 and THR011;
  - ✅ seed confidence codes: ETA008 LOW, ETA012 LOW (range).

## DECIDE

### D4. What makes a slot feasible for this shipment?
- **Answer:** all of the following must hold (`capacity/feasibility.py`):
  1. same facility;
  2. dock type (reefer → D5; >25 t → D6);
  3. weight ≤ dock maximum;
  4. no dock event overlapping;
  5. slot status OPEN;
  6. start ≥ planning ETA + gate-to-dock;
  7. occupancy (unload + 10 min changeover, overflow-only) fits in 1 slot or k consecutive free slots;
  8. inside facility hours (a start after 21:00 needs approval);
  9. inside the driver's window.
- **Reason:** several rules apply at once. An empty row is not a feasible slot.
- **Evidence:** ⏳ `audit/feasibility_check.md`, the check run on **SHP1014** (21 t → D2/D4 only), **SHP1015** (reefer, D5 maintenance → none) and **SHP1016** (31 t → D6, 90 min).

### D5. What does "available" mean while another driver is deciding?
- **Answer:**
  - **Shown ≠ reserved.** An offer holds no capacity.
  - **Available** = feasible now, with no active claim (HELD, PENDING_CONFIRMATION, CONFIRMED, IN_PROGRESS) and no unexpired hold.
  - A tap creates a 180-second **HELD** claim atomically. Others then see the slot as unavailable.
  - Expired holds are released lazily inside every transaction and by a 1-minute sweeper.
- **Reason:** two readers can see one slot (brief p.4 sequence).
- **Evidence:** ⏳ `docs/architecture/state-model.md` + race test output.

## COMMIT

### D6. When does an option become a hold, request, reservation or confirmed booking?
- **Answer:**

  | State | Created by | Capacity? | Driver sees |
  |---|---|---|---|
  | OFFERED | System (search) | No | "Options, not reserved" |
  | HELD | Driver tap | Yes, 180 s | "Held for 3 min, tap Confirm" |
  | PENDING_CONFIRMATION | Driver confirm at a third-party site (P1) | Yes, 30 min | "Waiting for warehouse" |
  | CONFIRMED | Driver confirm (own facility) or warehouse yes | Yes | "Confirmed: D2 11:30" |
  | EXPIRED / RELEASED / REJECTED | Timer / driver / warehouse | Released | Reason + next options |

- **Reason:** showing is not reserving; reserving is not confirming.
- **Evidence:** ⏳ transcript of the full flow + audit rows.

### D7. How do we order simultaneous requests when capacity runs short?
- **Answer:**
  - Order by **(priority class, planning ETA, request time)**: CRITICAL > HIGH > NORMAL > LOW.
  - A truck already unloading is fixed.
  - An early arrival never displaces scheduled work.
  - Bumping a CONFIRMED booking needs coordinator approval.
  - Within each truck, options are ranked by least wait, then fewest others moved, then preferred dock.
- **Lane:** D4 is a dedicated long-load lane (90-min slots). Normal loads use it only when no known long load needs that slot (flagged).
- **Allocator:** OR-Tools **CP-SAT** (2 s cap) with greedy fallback. Objective: least total waiting, then fewest missed appointments, then fewest changes to given promises.
- **Swap:** when a higher-priority truck needs a slot held by a lower-priority truck, the system proposes a **swap**. The coordinator approves with one tap, the DB exchanges both claims in one transaction, and both drivers are notified.
- **Reason:** fairness plus service levels. The order must be auditable ("priority-policy violations = 0").
- **Evidence:** ⏳ `scenarios/transcripts/D7-contention.md`, the policy tested on SHP1006/1012/1013/1014, against FCFS.

### D8. (Optional) When does the facility schedule recalculate, what is fixed, and what is the objective?
- **Answer:**
  - Recalculate on: an ETA update crossing a slot start, a gate-in, a dock event, or a contention tick (1 min).
  - Fixed: IN_PROGRESS and CONFIRMED bookings unless the coordinator approves a bump.
  - Objective, in plain words: *minimise total waiting and missed appointments, then the number of changes to promises already given.*
- **Evidence:** ⏳ replay of SHP1002 (in progress) + SHP1003 (early) + SHP1006 (late) showing the proposed sequence, plus the long-load lane vs soft-preference comparison.

### D9. How do we handle stale options, cancellations, duplicate messages and retries?
- **Answer:**
  - **Stale option:** re-validated at tap time. If it's gone, say so and re-offer.
  - **Cancellation:** releases claims at once and shows as available (APT1008).
  - **Duplicate message:** dedupe on external ID / fingerprint (THR009).
  - **Retry:** idempotency keys `hold:{offer}` / `confirm:{hold}` return the original result.
- **Evidence:** ⏳ one replayed case each: mid-chat slot loss; APT1008; THR001+THR009; double-tap confirm.

## FAIL SAFELY

### D10. What happens when no feasible slot exists?
- **Answer:**
  - Never invent one.
  - Create a ticket with a hand-off record: driver, trip, load, ETA + confidence, constraints, options tried with rejection reasons, rules hit, deadline.
  - The driver hears who will contact them and by when.
  - A failed notification (OM004) counts as **not delivered**: re-route to the shift manager and raise an alarm.
- **Evidence:** ⏳ SHP1015 escalation message + ticket JSON.

### D11. What do we say when the preferred slot is not granted?
- **Answer:** a plain refusal: the reason, the best alternative, and what happens next. Draft messages:
  1. *"The 11:00 slot on D1 can't take your 21-tonne load (the dock limit is 20 t). The earliest suitable dock is D2 at 11:30. Tap to hold it for 3 minutes."*
  2. *"Another truck confirmed 12:00 a moment before you tapped. The next free slot after your 12:45 arrival is D4 at 13:00. Want it?"*

  Hindi, Hinglish and Punjabi versions come from i18n templates.
- **Evidence:** ⏳ two refusal transcripts (en + hi).

### D12. Which decisions need human approval or takeover?
| Trigger | Why | Route |
|---|---|---|
| No feasible slot | No safe automatic outcome | Ticket → coordinator |
| New start after 21:00 (RULE005) | Rule requires approval | Ticket → shift manager |
| Bumping or **swapping** a CONFIRMED/HELD booking for priority | Breaks a promise | Console one-tap approval (atomic swap) |
| Safety words (accident, injury, fatigue; hi/pa lexicon) | Safety | URGENT ticket |
| Penalty, compensation or detention claims | Money / disputes | Ticket → ops lead |
| Regulated or emergency load | Compliance | Ticket |
| Contradictory data (e.g. driver on 2 trucks, overweight booking) | Data can't be trusted | Ticket + data alert |
| Confirmation or notification failure | Unknown state | Ticket |
| Driver silent after 2 nudges | Stuck case | Ticket |

- **Evidence:** ⏳ `tests/test_triggers.py` + scenario transcripts.

## PROVE

### D13. How will we prove the system did not double-book capacity?
- **Answer:**
  - The database enforces one active claim per slot. Consecutive and squeeze claims go through the same check.
  - `tests/test_race.py` launches 10 and 50 concurrent hold and confirm attempts on the same slot (plus partial-overlap and self-replace cases).
  - It asserts exactly one winner and no active overlaps across the database.
  - A **negative control** (constraint removed) shows the double booking that would otherwise happen.
- **Evidence:** ⏳ `results/race_test.txt`, both runs.

---
## Evidence status after the build (28 Nov 2026)
✅ = evidence exists now (file / test / result). ⚠ = answer changed or partly built (see note). Numbers: `docs/BUILD-REPORT.md`.

| # | Evidence now | Status / note |
|---|---|---|
| D1 Collect | `agent/understand.py` (ETA, delay, range, latest finish, after-time); `tests/test_agent.py::test_loop01_clarify_then_yes`; golden g02/g03/g08; `results/scenario_transcript.md` item 2 | ✅ Max 2 clarifications, then tier 3 (`test_two_failed_clarifications_escalate`) |
| D2 Link | `gateway/auth.py` (driver ID + booking code → OTP; token carries driver + shipment); `tests/test_auth.py`; session key = driver:shipment | ⚠ The **booking code binds the trip at login**, so the two-trip chips (DRV004, DRV007) are no longer needed |
| D3 ETA | `capacity/repo.py::latest_eta` (precedence ops override > gate-in > warehouse estimate > driver > plan), confidence buffer 0/15/30 min, `models/eta_slip.py` | ⚠ Delay-only: ask once with a guess ("do you mean ~12:00?"); a "yes" records it as MEDIUM. Seed ETA mislabels are detected (`ETA_SOURCE_MISLABELLED`) |
| D4 Feasible | `capacity/feasibility.py`; `tests/test_capacity.py` (reefer → D5, heavy → D6, overweight excluded, breakdown window, overrun spill, latest finish, after-hours) | ✅ SHP1014 never on D1/D3; SHP1015 none (escalated); SHP1016 D6 only |
| D5 Available | Offers hold nothing; `holds` + `slot_claims`; lazy expiry in every transaction + 1-min sweeper; `test_hold_expires_lazily_and_frees_slot` | ✅ |
| D6 States | `capacity/engine.py` (offer → HELD 180 s → CONFIRMED; tier 2 → PENDING_APPROVAL 10 min; EXPIRED/RELEASED/REJECTED) | ⚠ PENDING_CONFIRMATION is used for third-party sites, but the warehouse-reply flow (30-min expiry) is not built |
| D7 Order | `capacity/allocate.py`, `results/replay.json`, priority-violation check in `scenarios/run.py` | ⚠ Greedy + repair is the default (CP-SAT optional, no gain shown yet). Swap: `request_swap` + approval + atomic `_swap`, tested. Seed case: CRITICAL wait 55 → 0 min |
| D8 Recalc | Contention tick (1 min), `apply_dock_event` re-plan, confirm re-checks dock events; replay with in-progress, early and late trucks | ⚠ Automatic re-plan on an ETA update crossing a slot start is not built (the driver's new ETA triggers fresh offers) |
| D9 Stale/dupes | Offer ownership + supersede + expiry (`test_offer_ownership_and_supersede`); THR009 fingerprint dedupe (`test_loop07_retry_is_deduplicated`); Idempotency-Key on every write; double-tap confirm (`test_double_tap_confirm_books_once`); cancelled rows hold no claim | ✅ |
| D10 No slot | `agent/nodes.py::escalate` + hand-off record; SHP1015 in the scenario; OM004 → `NOTIFICATION_NOT_DELIVERED` alert | ✅ Ticket includes ETA, constraints, rejected docks with reasons, options tried |
| D11 Refusal | `slot_taken`, `no_earlier`, `escalated_no_slot`, `cancelled` templates in 4 languages; `test_slot_taken_returns_fresh_offers` | ✅ |
| D12 Human | `config/exceptions.yaml`, `capacity/tiers.py`, safety lexicon (en/hi/hi-Latn/pa); tests for safety, penalty, regulated, contradictory data, no slot, approval timeout, kill switch | ⚠ "Driver silent after 2 nudges" is in the tier rules but the nudge job is not built |
| D13 Proof | `tests/test_race.py`, `results/race_10.json`, `race_50.json`, `race_negative_control.json`, `scripts/evidence.py` | ✅ 1 winner of 10 and of 50; control double-books 10/10; 7 integrity queries empty |

## Policy note: specialised docks (D5 reefer, D6 heavy)
- **Decision (as built):** a normal load is offered **standard docks only**. D5 and D6 are kept for the loads that need them (RULE003, RULE004). This matches the data guide (its availability query filters normal loads to `dock_type = 'STANDARD'`) and the seed bookings (D5 and D6 hold only reefer and heavy loads).
- **Why:** specialised docks are the scarce resource. SHP1015 (reefer) already escalates because D5 is its only compatible dock. Lending D5 to a normal truck could turn the next reefer arrival into a no-slot case.
- **Recommendation for the warehouse operator (not built):** lending idle specialised capacity to a normal load may be worth a pilot, for example only near-term, only when no matching load is pending, and with matching loads keeping priority. It is the **warehouse operator's decision** whether to switch such a rule on. If they do, it works like this:
  - A lent specialised slot is shown as **"needs coordinator approval"**. Tapping it places a short system hold and asks the coordinator (tier 2) to approve, with a timeout (10 min).
  - **Approved** → booked, and the driver is told.
  - **Declined, or no answer before the timeout** → the hold is released, **nothing is booked**, and the driver is asked to **choose another slot** from fresh compatible options. The system never books the specialised slot by default, and never moves the driver to a slot they did not pick.
  - A matching (reefer/heavy) load that later needs the dock keeps priority, through a coordinator-approved bump.
  - **Until the operator switches the rule on**, normal loads see and book standard-dock slots only.

## Policy note: lateness thresholds and swaps
- A slot starting more than **120 / 180 / 240 / 360 min** after the original appointment (CRITICAL / HIGH / NORMAL / LOW, `config/scoring.yaml`) needs coordinator approval (tier 2). Timeout → tier-3 ticket, so a person contacts the driver. The slot is never booked silently.
- **Recommended next (not built):** tell the consignee proactively when a delivery will slip past its commitment, and attach detention/penalty facts to the ticket (money stays with people, brief p.9).
- **Swaps:** a coordinator proposes swapping two confirmed bookings at one facility. The engine checks both trucks fit the other's dock and time; the swap is atomic and happens only on approval.
