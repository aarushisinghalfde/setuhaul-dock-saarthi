# E. Consultancy and Workflow-Pattern Notes (SetuHaul Mini Project 2)

Read in full: 2026-10-07 Architecture Canvas and Trade-offs; 2026-10-21 Effort Estimation; 2026-10-29 ROI, Ethics and AI Governance; 2026-09-23 PRD Advanced; 2026-09-22 Workflow Patterns 1; 2026-09-26 Workflow Patterns 3.

Coverage gaps: the named patterns (prompt chaining, routing, parallelization, orchestrator-workers, evaluator-optimizer) are taught only in LangChain terms. The 10-07 session ran out of time before the trade-off log and "defense" part, so no ADR template was shown. No Mini Project 2 rubric appears.

## 1. Architecture canvas and defensible decisions (10-07)

- **Seven zones:**
  1. Business objectives (which KPIs move)
  2. Constraints and stakeholders (limits; who decides)
  3. Data and sources (where truth lives, how work flows)
  4. Components (each named by its job)
  5. Interfaces (who hands what to whom; what if it fails; owner)
  6. Risk register
  7. Trade-off log (what we give up, why, under which constraint)
- Zones 1-2 come from the PDS and RAPID (quiz answer). Zone 6 is partly built from RAPID's assumptions, implications and dependencies. Zones 3-5 and 7 are new work.
- **Traceability:** every component and every pain mark cites a RAPID requirement ID (R1 must, R2 should, etc.) or a figure from the brief, plus evidence.
- **Stakeholder map:** want, fear and boundary for each stakeholder. Example: the IT lead's boundary was "no new hardware, under 300 ms"; their fear was being blamed when it is slow. The design must sit inside every boundary.
- **Framing:** what the client asks for is a wish, not a requirement. Separate discovery framing from client framing, label each assumption verified or unverified, and keep the PDS honest. If the client insists anyway, record it in RAPID.
- **Workflow map:**
  - Draw a swimlane (one lane per actor, one box per step, one arrow per handover).
  - Mark the pain with evidence. Note each step's data source, how fresh it is, and its owner. Circle the first fix.
  - The pain often appears in a different lane from its cause.
  - Map the states between events (waiting, in transit), with timers. Spotting these states is what separates strong FDEs.
  - Scope to a thin operating slice: one trigger, one output.
- **Warning (Zipcart case):** the shelf data was 15 minutes stale and had no owner. An AI optimiser on top would send pickers to the wrong shelf faster, because AI amplifies a broken process. Diagnose before proposing a solution.
  - SetuHaul: check how fresh the dock and slot data is, and who owns it, before trusting the agent.
- **Risk register row:** risk, likelihood, impact, mitigation, owner, safe failure. Example: stale data, High/High; show the record's age and name a data owner; store ops lead; fall back to the plain list.
- **Fallback is a must-have:** if the 300 ms budget is missed, show the plain list at once (quiz answer).
- **Interface questions:** empty retrieval, latency per hop, freshness, guardrails before or after the LLM (both costs extra calls and latency).
- Test first the assumption that would cost the most money if it were wrong.

## 2. Estimation, ROI and governance for the readout (10-21, 10-29)

- **Cost buckets (10-21):** people; technology CAPEX and OPEX (tokens and cloud are where projects get burned); data preparation estimated separately; compliance (one proposal lost 3.5 weeks to an unbudgeted AI-governance review); change management across everything.
- **Sizing:** T-shirt sizes, each with a range and assumptions. XL has no upper bound, so treat it as a flag and split it. Classic buffers are 10-25%; AI work can overrun by 2x.
- **Five questions before any number:**
  1. What exists today?
  2. What is the riskiest unknown?
  3. Whose effort am I estimating (include the client's)?
  4. Which bias am I prone to?
  5. Is every number backed by data?
- **Seven mistakes:**
  1. Optimism
  2. Ignoring scale and change management
  3. Ignoring costs you cannot control, such as tokens
  4. Confusing elapsed time with effort
  5. Accepting the client's scope unchallenged
  6. A single number instead of a range
  7. Leaving out client UAT and post-launch work
- **Presenting an estimate:**
  - Give a range.
  - Name assumptions and client dependencies, and put them in the contract.
  - Declare the contingency.
  - Version it, with a trigger ("valid for 30 days").
  - Fixed price for the core; a range for externally driven costs (tokens, LLM, cloud).
  - A weekly overrun clause and SLAs for the client's own obligations.
  - 2-3 options with trade-offs, plus the "art of the possible".
  - Show the value curve after go-live: AI value arrives with adoption.
- **Don't:** pick the LLM for the client (their IT decides); price on outcomes when value depends on humans adopting the tool; quietly pocket a token-price drop.
- **Readiness score (10-29):** P = (SA − AI) / OFFR, i.e. strategic appetite (desire) minus adoption inertia (fear), divided by operational friction (frustration). Fix friction first and inertia drops.
  - Motor-claims example: (8 − 5) / 4 = 0.75. After unifying the claims data and co-designing with the surveyors, it rises to 2.5 ("gate before scale").
- **ROI** = (net benefits − investment) / investment × 100.
  - Example: 3-year benefits of ₹19.5 cr against ₹8.5 cr gives 129% ROI and a ~10-month payback. A delayed scenario still gave 53%.
  - Also give NPV, payback and IRR, plus pessimistic, likely and optimistic scenarios, and name the shortfall risk.
- **Boards:** they care about *why* and *what*, not *how*. A CEO loses their job over a breach, bias or governance failure, not over missed revenue.
- **Governance checklist:**
  - Documented intended use
  - Stakeholder analysis
  - Explainability
  - Fairness testing
  - Consent
  - The oversight mode: human-in-, on- or in-command
  - L1-L4 escalation with named contacts
  - Incident-response protocol
  - Bias and stress tests
  - Launch ethics checklist
  - Drift monitoring
  - Map of who owns, sees, edits and deletes each piece of data
- **Regulation (as stated):** India's DPDP Act (said to apply from 13 May 2027; up to ₹250 cr per breach); EU AI Act/GDPR (up to €35M or 7% of turnover); NIST AI RMF; China's CAC. With vendors, sign an NDA and an NUA (non-utilisation agreement).

## 3. PRD acceptance criteria, edge cases and review (09-23)

- **Format:** Given [state], When [trigger], Then [visible result + limit], e.g. "within 1.5 s". Include the non-functional dimensions: data, performance, access, audit, accessibility.
- **Four tests:** QA can test it without asking the PM; the result can be measured; there is one interpretation; it covers one scenario.
- **Avoid:** fast, easy, intuitive, graceful; several scenarios in one line; implementation dressed up as an outcome; missing limits; happy path only; negative phrasing ("not lost" should become "saved").
- **Five edge-case categories:** empty, error/timeout, boundary, concurrent, permission. At least one per acceptance criterion.
  - Boundaries: test below, at and above the limit.
  - Concurrency: a double-click is handled with an idempotency key, giving one charge, the same ID and one final state. This is the model for proving no double booking.
- **AI edge cases:**
  - Empty output: fallback plus retry.
  - Low confidence: human review.
  - Unsafe content: block and log.
  - Wrong format: validate, retry, fall back.
  - Slow response: progress, timeout, keep the user's work.
  - Conflicting sources: cite the source.
  - Define both the useful and the safe response.
- **Document an edge case if it** could cause harm, financial loss or a compliance breach; is likely; would make the team diverge; or would be costly to fix later. Record: scenario, expected behaviour, fallback, what gets logged, owner.
- **Review-ready PRD:**
  1. TL;DR (what, why now, not building, decision needed by when)
  2. Sign-off table (reviewer, decision, deadline, status)
  3. Out of scope
  4. Edge-case table
  5. Open questions with owner and due date
  6. Change log
- **Running the review:** a 3-day window, chase 1 day before, and state any "silence = approval" rule upfront.
  - Disagreement: write the decision, show the trade-off (risk, time, cost, customer impact), name the owner with authority, update the scope and log.
  - Late requests: add now, defer (with the reason), or escalate.
- **Final test:** could engineering build it, QA test it, and each stakeholder decide without asking what you meant?

## 4. Workflow patterns (09-22, 09-26)

- **Workflow or agent:** a workflow is deterministic, an agent is probabilistic. The key decision was "AI in the right position" (09-22). For SetuHaul, keep scheduling deterministic and use the LLM only for language and classification.
- **Input gate first:** a plain-Python RunnableLambda rejects messages that are too short, too long (token cost) or missing fields before any LLM call.
- **Chaining:** LCEL pipes. Wrap every function as a runnable so the chain shows up in LangSmith.
- **Structured output:** a Pydantic schema with Literal enums via `with_structured_output`, plus a 0-1 confidence score (≥0.9 only when the policy clearly settles the case).
- **Parallelization:** a RunnableParallel fan-out (extract, summarise, deterministic Python flags, passthrough) merged by a build-brief step. Parallel saves latency, not tokens. The sequential fan-out was the planted bug (09-26).
- **Routing:** the router returns route, reason and confidence into a RunnableBranch, with `human_review` as the default. Session 11 is referenced for two routers and a "routers disagree" flag.
- **Human evaluator:** two drafts (warm or concise) for a person to approve, edit or override, with a confidence threshold and a maximum number of revision rounds. A lower threshold automates more but errs more.
- **Orchestration (10-29):** four roles: orchestrator, validator, communicator (does all reads and writes), executor. Jumping straight to the executor is how guardrails fail.
- **Evaluation:** a human-labelled golden dataset (`true_route`), kept out of the build and compared at the end. Most of the effort is evaluation. Batch runs with `max_concurrency`.
- **API:** GET only reads; POST has side effects (100 calls = 100 LLM runs or bookings). Status codes 404, 405 and 422 are client errors; 500 is a server crash. Log decisions to append-only JSONL.
- **Adoption is part of the FDE's KPI:** give users a simple UI and hide the agent internals. Vibe-code if you like, but decide the architecture first and understand the code.

## 5. Do, don't, and grading signals

- **Do:** traceability, evidence, owners, fallbacks, ranges, three scenarios, governance from day one, a decision log.
- **Don't:** start from the solution, put AI on stale data, write vague acceptance criteria, give single-number estimates.
- **Grading signals (no rubric given):** the 10-07 quiz answers; the board-ready ROI pitch practice (10-29); the PRD final test (09-23); making the fan-out parallel (09-26). The course says deployment will be on AWS AgentCore (09-22).
