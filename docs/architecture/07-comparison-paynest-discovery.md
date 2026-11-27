# Comparison: our DockSaarthi plan vs `niti007/paynest-support-discovery`

**What that repo is:** an FDE Academy teaching case (Ramco Payce / PayNest). It holds a messy data room, a seeded data generator, a learner brief (`Case.md`) and a hidden trainer answer key. There is **no application code or architecture**. The four required phases are **Discover → Diagnose → Architect → Solutionise**. Ground rule: every claim traces to the data room; conflicts are flagged; undecidable points are stated with a plan to resolve them.

So the comparison is about **method and deliverables**. Our tech stack is unaffected.

**How we use it (user, 27 Nov):** a *reference checklist* of what a system like ours should consider. Our plan is already more detailed. The points below are folded into the PDS and readout while building; they are not new scope.

## 1. Phase-by-phase
| PayNest phase deliverable | Our status | Gap → action |
|---|---|---|
| **Discover (a)** Problem brief ≤2 pages with file/ticket evidence | Discovery report §1.1 + data findings with query evidence | Condense into a **2-page Problem Definition Sheet** (brief deliverable 1) with row IDs (SHP/APT/THR) |
| **Discover (b)** Stakeholder claims: confirmed / contradicted / unsettled | Data audit lists defects, but **claims are not classified** | **ADD a claims table** covering the brief's and data guide's claims (e.g. "one active booking per slot is enforced" = *confirmed for slot ID, contradicted in time*; "no live GPS" = confirmed; "the dock scheduler knows capacity" = contradicted, since dock events aren't reflected in slots; "the messaging system holds confirmations" = contradicted by OM004/OM002) |
| **Discover (c)** 3–5 metrics a CFO accepts | 13 gates + the brief's 9 measures | **ADD a CFO view:** coordinator minutes per exception, detention minutes avoided, cost per resolved exception, double-booking incidents (0), escalation SLA |
| **Discover (d)** Open questions and who to ask | Assumption register | **ADD an owner column** (ops head, warehouse planner, IT/DBA, carrier) |
| **Diagnose (a)** Current-state flow from records | User journey (narrative) | **ADD a current-state swimlane** built from the seed records (shipment → ETA update → chat → appointment → check-in → dock event), with timestamps from the data |
| **Diagnose (b)** Gaps between documented and actual practice, **ranked by cost** | Defects listed, not cost-ranked | **ADD a cost-ranked gap list** (wait minutes, wasted dock minutes, coordinator touches); assumptions labelled |
| **Diagnose (c)** "What the problem IS and IS NOT" | Implicit | **ADD:** *IS* = promise integrity under contention plus slow exception handling. *IS NOT* = route optimisation, GPS tracking, a chatbot for its own sake, cutting coordinators |
| **Architect (a)** Diagram | L1/L2 in v2 | OK. Render proper diagrams for the deck |
| **Architect (b)** **Each component ← evidence + what happens without it** | Principles traced to course sources; **components not traced to data** | **ADD an evidence-to-architecture table** (see §2) |
| **Architect (c)** Safety, privacy, failure behaviour | Guardrails, triggers, fallback | OK. Add a DPDP note (driver phone/licence = PII) |
| **Architect (d)** Cost model for the peak period against constraints | Budget targets only | **ADD a peak cost model:** 35 messages/30 min spike and a 25-exception normal day × tokens × price, plus infra per month; compare with coordinator minutes |
| **Architect (e)** Integration constraints | Implicit (single DB snapshot) | **ADD:** the 5 source systems (transport, dock scheduler, gate check-in, chat, messaging) are read-mostly. We write only appointments/claims/tickets/audit; the email gateway is unreliable (OM004) |
| **Solutionise (a)** Phased plan, smallest useful first release | Slices S0–S6 | **ADD a "Release 0":** coordinator console + capacity/allocator, with no agent (mentor's "tool first, agent second") |
| **Solutionise (b)** Eval plan with a test set from real records | Golden set from seed threads + synthetic cases | OK. Label which cases are real seeds vs synthetic |
| **Solutionise (c)** Honest business case with alternatives | Readout planned | **ADD alternatives:** (1) do nothing; (2) coordinator tool only; (3) tool + agent (ours); (4) plus GPS. State honestly: no headcount cut, coordinator time shifted to exceptions |
| **Solutionise (d)** Risks, rollout, rollback | Risk table + kill switch | **ADD a rollout plan:** shadow mode (agent proposes, coordinator confirms) → one facility → all facilities. Rollback = kill switch to tickets-only |

## 2. Evidence-to-architecture (to be completed in the PDS)
| Component | Evidence in the data | Without it |
|---|---|---|
| Slot claims + DB uniqueness | APT1013A/APT1014A competing pending holds; legacy overlaps APT1002/1004, APT1007/1014A/1017 | Two drivers promised one dock (brief p.4) |
| Feasibility rules (type, weight, events) | SHP1014 21 t on a D1 20 t dock; SHP1005 on broken D3; SHP1015 reefer vs D5 maintenance | Infeasible promises; trucks turned away at the dock |
| ETA confidence rule | ETA008 "late by one hour" (LOW); ETA012 range; SHP1006 two updates | Planning on a guess; missed slots |
| Trip resolution in the gateway | DRV004 (SHP1004 + SHP1020); DRV007 on 2 trucks | Wrong shipment rescheduled |
| Dedupe + idempotency | THR001/THR009, EXC001/EXC009 same key | Duplicate exceptions or bookings |
| Escalation + hand-off | SHP1015 no feasible slot; OM004 failed email | Driver stranded; silent failure |
| D4 long-load lane + CP-SAT | 4/15 standard loads are 70–75 min; slots are 60 min | Overruns spill; waiting cascades (DEVT003) |
| Data alerts | 11 planted defects (discovery §1.6) | AI on stale data makes errors faster (10-07 warning) |
| Multi-language | 11/15 drivers Hindi belt, 1 Punjabi | Drivers fall back to phone calls |
| Audit trail | No booking history beyond `is_current` | Disputes can't be settled |

## 3. Practices worth adopting
1. **Seeded generator** (`generator/generate.py`, `random.seed(42)`) for synthetic spike data and extra cases, so results reproduce byte for byte.
2. **One analysis script** (`scripts/evidence.py`) that **recomputes every number quoted in the docs** from the data. No hand-typed figures.
3. **Ground rules in our docs:** every claim cites a row ID or query; conflicts are flagged; undecidable points become open questions with an owner.
4. **Problem before solution:** the PDS states what the problem is NOT.

## 4. Stack comparison
Not applicable: the repo has no stack. Its one architecture hint (operational data in a DB, searchable knowledge in a vector store) **supports our no-RAG decision**, because SetuHaul has no searchable knowledge corpus and all facts are operational rows.
