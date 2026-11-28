# DockSaarthi: client readout

**For:** the SetuHaul Head of Operations and the warehouse planner · **Date:** 29 Nov 2026 · **Status:** pilot live

## 1. The problem, in your words
When a truck runs late, the driver phones a coordinator, who re-plans the dock by hand. On a normal day that's
15–25 exceptions. During a spike it's 20–35 messages in half an hour, handled by five coordinators. Two things
go wrong:
- drivers wait for an answer, and then wait again at the gate;
- under pressure, the same dock slot can be promised to more than one truck.

Your own data shows the strain. We found 11 kinds of problems in the 4 August snapshot:
- bookings on docks too small for the load;
- unloads longer than their slot;
- a dock breakdown that never closed its slots;
- one driver recorded on two trucks at once;
- warehouse confirmation emails that silently failed.

## 2. What DockSaarthi does
- **Drivers** message in English, Hindi, Hinglish or Punjabi. Within about 3 seconds they get up to three dock
  times that really fit their truck, the dock's weight limit and the day's rules. They tap one to hold it and
  again to confirm.
- **The slot is locked by the database itself.** In a test where 50 drivers asked for the same slot at the same
  moment, exactly one got it and the other 49 were offered alternatives. When we deliberately removed the lock,
  double bookings appeared, so the lock is what protects you.
- **People stay in charge of what matters.** Safety, penalties, contradictory data, regulated loads and cases
  with no feasible slot go straight to a coordinator, with the driver's message, the trip details and the
  engine's best options already filled in. One click (**Take**) silences the assistant on that conversation.
- **Coordinators see everything:**
  - a live dock timeline;
  - approvals and FYIs;
  - tickets;
  - every conversation, with what the driver said (and its translation), what the system understood, why each
    option was offered, and how confident it was.

## 3. Results so far
| Measure (from the brief) | Result | Where it comes from |
|---|---|---|
| Conflicting allocations | **0** | scenario run, 50-way race, CI check on every release |
| Resolved without coordinator takeover | **88%** of scenario cases; **79%** of live pilot conversations so far | scenario run; live console |
| Time to a usable answer | **2.7 s** typical, **3.7 s** slowest 5% (live, real model) | live pilot |
| Priority-policy violations | **0** | scenario run |
| No-slot cases escalated with a hand-off | **100%** | scenario run + live tickets |
| Clarification questions per case | at most 1 | scenario run |
| Options later found infeasible | 2 of 31 offered, both re-offered at once (another driver took the slot; a breakdown after the hold) | scenario run |
| Model cost | ≈ $0.0006 per message | live pilot |

**How the scheduling choice was made (warehouse planner).** On the snapshot's six contending trucks, we compared
three rules:
- **First come, first served** gives the lowest average wait (21.7 min), but makes higher-priority loads wait
  longer.
- **Our priority rule** (greedy with repair) cuts the priority-weighted wait by **38%** (370 → 230). The cost is
  a small rise in average wait (25.8 min).
- **An optimiser** (CP-SAT) found the same plan, which tells us the simple rule is already at the optimum for this
  case.

All six trucks were served under every rule.

## 4. What changes for each role
| Role | Before | With DockSaarthi |
|---|---|---|
| Driver | Calls, waits, gets a time that may already be taken | Answer in seconds, in their language; a confirmed slot that can't be double-booked |
| Coordinator | Every exception by phone | Handles only approvals and the cases that need judgment; everything else arrives as an FYI |
| Shift manager | No view of what was decided or why | A trace and an audit record for every decision; approval rights for bumps and after-21:00 slots |
| Warehouse planner | Slots drift from reality (breakdowns, overruns) | Dock events and overruns are taken into account before any offer |

## 5. Honest limits
- The pilot runs on the 4 August snapshot with a fixed scenario clock, plus synthetic Mumbai sites to reach your
  6 facilities and 32 docks.
- **Location:** drivers can share it so the route-based ETA is used. Without a routing key, the distance is a
  labelled straight-line estimate.
- **Hosting:** the assistant runs inside the main service today. A dedicated agent runtime is prepared but not
  yet switched on.
- **Model:** the live system uses Gemini 2.5 Flash through OpenRouter. The AWS Bedrock models are wired in the
  code but were blocked on our AWS accounts.
- **Specialised docks** (D5 reefer, D6 heavy) are kept for the loads that need them, as your data guide and bookings do, so a normal truck may wait for a standard dock while D5 is idle. Lending idle specialised capacity is a decision for your warehouse team (see next steps). Until you approve it, no driver is ever put on a dock of a different load type.
- **Driver waiting time** depends on real dock capacity. DockSaarthi finds the earliest feasible slot, but it
  cannot create capacity.

## 6. Proposed next steps
1. Two-week shadow run at Jaipur DC: coordinators see DockSaarthi's proposal next to their own decision.
2. Connect live GPS or telematics where it exists, and a routing key for real truck ETAs.
3. Fix the data issues at source (dock events closing slots, the confirmation email list).
4. Decide whether idle reefer/heavy capacity may be lent to normal loads (near-term only, no matching load pending, matching loads keep priority via a coordinator-approved bump). We would build it as a rule you switch on: each such booking needs a coordinator's approval within 10 minutes; if it is declined or not answered in time, nothing is booked and the driver is asked to pick another slot.
5. Go live for normal-priority loads first. Keep approvals for critical loads until the shadow run proves the
   rules.
