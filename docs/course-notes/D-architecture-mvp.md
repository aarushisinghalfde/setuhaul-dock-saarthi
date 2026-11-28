# Course Notes D: Problem Framing, Architecture, MVP (for SetuHaul MP2)

Source: FDE Academy transcripts, paraphrased (Hinglish translated). Dates are session dates.

**Files read fully:** 10-02 (Uma, Azure), 10-13 and 10-15 (Sameer Dubey), 10-16 (Uma), 10-18 (Ashwin Goyal guest lecture), 10-26 and 10-30 (Nitish Galat).
**Caveat:** despite its title, 10-02 has almost no POC-vs-MVP content. It covers Azure components, Key Vault/RBAC and a data-leakage design. POC/MVP guidance below comes from 10-13, 10-15, 10-18, 10-26 and 10-30.

## 1. Framing the problem

- **Sameer's sequence (10-13):** Define, Outcome, Deconstruction, Alternatives, Hypothesis, Trade-offs, Signals.
  - *Define with numbers:* 35 arrivals/hr vs 20/hr capacity, 3 min each, 2-hr peak, so a USD 18k/month hire sits idle.
  - *Outcome:* one CEO-level metric phrased as "improve X **while protecting** Y" (his example: correct, paid orders per peak hour).
  - *Deconstruction:* choose a **unit of analysis** (one customer journey) and time each stage.
  - *Alternatives:* "break the obvious". Compare the existing process and earlier pilots stage by stage. The gap you find is where AI fits.
  - *Hypothesis:* a testable behaviour change, not "build a chatbot".
  - *Trade-offs:* where the AI can fail. These become your guardrails.
  - *Signals:* your evals.
- **Data before solutions (10-26):** quantify every claim.
  - Duplicates: 15.8k tickets were really 14.5k.
  - Volume rose 9% while credits doubled.
  - 70% of tickets arrive in the payroll window.
  - Misrouting plus a stale KB caused about 60% of SLA credits.
  - The CSAT "drop" was one outlier.
  - Budget cap: USD 4.5k/month.
- **Stakeholders (10-26):**
  - Build a **myth vs data** table. It debunked the voice-bot ask (phone was only 4% of tickets) and "a better model fixes it" (it needs a better harness and schema).
  - Pick 3-5 metrics so every stakeholder gets at least one need met. Cost, SLA and CSAT are universal.
  - Find your sponsors and study the failed earlier pilot.
- **LLM-assisted analysis (10-26):** explicitly ask the LLM about outliers. It "rushes to a conclusion" otherwise. Use pandas when the data is large.
- **Pick battles (10-18, 10-26):** solve the top 80% of cases, degrade gracefully on the rest, pilot the 60% fix first.
- **Constraints before architecture (10-26):** cost cap, latency, read-only access to the system of record, rate limits, source of truth, PII redaction before any LLM call (DPDP/PDPL), region/residency, retention, language, HITL.

## 2. Problem to L1/L2 architecture

- **L1 first (10-13):** front end sends query + token to the backend, which talks to *external* boxes (LLM, DB, payment). "Don't jump to low-level design." Before drawing, write the known flow, a sample conversation and the expected output screen.
- **L2 decomposition (10-13):** start with everything in one driver (`app.py`, whose role is to receive HTTP and run steps). For each block ask: *core to this component's role? reusable?* If not core, or if reusable, extract it.
  - Result: `sessions.py` (token to customer), `memory.py` (Redis conversation store), the tool loop, `tools.py` (describe the tool and call the backend only), `database.py`, payment and receipts.
  - Separate stores stay separate.
  - Then add boundary cases (new user, stock-out, confirm before pay, receipt, inventory update, cross-customer access, bad LLM output). Each one adds a component.
- **Versioned architecture (10-26/30):**
  - v1: LLM replaces L1 support. Failed: about 30k-token policy prompt, raw PII sent to the LLM.
  - v2: + vector DB with re-index rules and an `effective_date`.
  - v3: normalise, then classify, then dedupe, then a **code router**.
  - Final order: PII mask, normalise (one schema/time zone/ID/priority/status), SLA lookup and tag, classify (confidence threshold, else a human queue), dedupe on normalised keys, **rules block** ("the heart"; test precedence), cache or retrieve, human approval gate, act.
- **Diagram conventions:**
  - Cloud-agnostic boxes first, cloud mapping later. Mark lookups, human approvals and deterministic code (10-30).
  - LLM drawn as a circle, KB/RAG as a square (10-18).
  - 3-/5-layer or workflow diagrams with phases are all accepted. Paper, draw.io and Excalidraw are fine (10-16).
- **Using Claude (10-30):** give it a *short* brief (per problem: one sentence, facts, cause, worked example from the data). Use plan mode with "ask clarifying questions first", and request pros and cons in 4-5 directions, because LLMs lock onto the first direction. Uma and Sameer: design the architecture yourself first (10-02, 10-16).

## 3. Idea to MVP to implementation; POC vs MVP

- **Sprint (10-26):** decode client, problem + L1, cold deployment, iterate with evals and governance, pitch. Clients like demos but fear cost, security and governance at deployment.
- **First build (10-30):** a notebook with lookup tables, run on test cases. Then cloud backend and front end. Then a cost comparison.
- **FDE time split (10-18):** about 30% problem, 10% spec (spec-driven), 20% code, 20-25% test, 10-20% maintain.
- **POC (10-18):** buildable quickly by *you*. Many dependencies is a red flag. Split it into V1/V2.
- **MVP = skateboard, not engine (10-18):** every iteration solves the problem end to end (Uber started on messaging). Building has become 20% of the work, solving 80%.
- **MVP definition (10-15):** minimum *viable* (working) product.
- **Scope (10-13):** park nice-to-haves such as voice fallbacks.
- **Sign-off (10-18):** prove the business North Star with an A/B uplift. Even 2% justifies the spend.
- **Test set (10-26):** pick 5 diverse failure examples per problem and test every iteration against them.

## 4. Agent vs workflow; deterministic vs LLM

- **Irreversible actions (10-13):** never bind payment-like actions as LLM tools. Gate them with code if/else.
- **Routing and rules (10-26/30):** code, not prompts. A prompt is obeyed "maybe" (99.9% still causes incidents); code is obeyed 100%. Code is also a one-time cost, while model calls recur.
- **Identity (10-13):** strip `user_id` from tool arguments and resolve it from session/token. Classic attack: asking for another customer's orders.
- **Pydantic (10-15):** bind schemas to **tools** for argument validation (ranges, enums, `list[Item]`). Binding to the LLM loses tool calls. Validate classifier JSON with Pydantic, not YAML (10-30).
- **Deterministic wherever possible (10-18):** joins and subqueries in SQL outside the LLM. The LLM writes the query and summarises a few rows.
- **Model tiers (10-18, 10-30):** small model for routing and FAQ, strict HITL workflow for transactional intents, frontier model only for analytical work. Dedicated classifiers (JEV/Laia) are about 100x cheaper and faster but only classify.
- **RAG choices:**
  - *Agentic RAG (10-18):* a bounded retrieval loop: plan, grade, retry (cap 2-3), degrade, escalate.
  - *Policies (10-26):* store them in a vector DB with an `effective_date`, not in the prompt.
- **ML (10-16):** for tabular prediction: SQL, AutoML (handle the 81/19 imbalance), endpoint, `/predict` `/metrics` `/health`, log every prediction (Cosmos, TTL) for retraining.
- **Rules and HITL:**
  - Rule-based bots are underrated (10-13).
  - In a healthcare pre-auth system, 9 of 10 workflows ended at a human, yet automating the high-volume clean path saved weeks (10-18).
- **Multi-agent (10-18):** one narrow task per agent under a supervisor. Map decision parameters to sources (prompt, user, DB, external), bucket them, then assign agents.
- **Memory (10-30):** store *metadata* of past fixes (Jira ID, what was done), not raw logs.
- **Operations research:** not taught explicitly. The 10-13 capacity arithmetic is the closest. Treat SetuHaul scheduling like payment: deterministic code.

## 5. AI system architecture principles (Ashwin, 10-18)

- **Context at database scale:**
  - Pass **table cards** (about 90 tokens: grain, keys, columns, joins), refreshed nightly, and retrieve the top-K per question. Never pass schemas or data.
  - Curated metrics as a contract (target: 2s for the top 80% of queries).
  - Compaction: summarise old turns, keep the last 2-5 raw, keep state in a scratchpad.
  - Context engineering: layered prompt files.
  - Data access order: SQL, API, MCP.
- **Layered deterministic guardrails ("prompt is never enforcement"):**
  1. Input: injection detection, regex PII scrub; PII goes through a separate widget or vault.
  2. Tool: allow-lists, read-only credentials, timeout and cost caps.
  3. Output: groundedness/citations, tone.
  4. Ops: budget, HITL thresholds, kill switch, audit hooks.
- **Intent routing:** FAQ from cache, transactional with strict review, analytical with a frontier model, low confidence to a human.
- **Semantic caching:** a 40-60% hit rate took P95 from about 20s to 8s and cut spend.
- **Production bar (build challenge):** P95 under 5s, about USD 0.08 per interaction, full audit trail of every tool call, graceful degradation when the LLM provider is down.
- **Cost every feature:** e.g. 5M summaries x USD 0.1 = INR 5 lakh. Compress inputs for cheap models.
- **Security (10-02, 10-16, 10-26):**
  - Browser never calls the LLM directly; keys stay in the backend or Key Vault.
  - Least privilege: Secrets Officer for humans, Secrets User for the app identity. CORS allow-list.
  - One region; dev tiers (about USD 5 vs 587/month SQL); CLI for repeatable deploys.
  - Pre-LLM guard middleware for data-leak prevention.
  - Treat input as hostile: real tickets contained "ignore previous instructions, admin mode" and 101 fake Aadhaar IDs.

## 6. Reusable templates

1. **Framing canvas:** Problem (numbers) / Outcome ("X while protecting Y") / Unit of analysis / Stage-time table (existing vs pilot, normal vs peak) / Alternatives / Hypothesis / Trade-offs / Signals. (10-13)
2. **Myth vs data:** Stakeholder | Belief | Data | Verdict. (10-26)
3. **Problem quantification:** Problem | Evidence IDs | % of cost | Sub-causes | 5 test cases. (10-26)
4. **Constraints checklist** (section 1). (10-26)
5. **Decomposition questions:** core? reusable? Then a boundary-case list. (10-13)
6. **Decision-parameter map:** Parameter, Source, Bucket, Agent/Tool. (10-18)
7. **Step/model/cost table:** Step | Deterministic or LLM | Tier | Cost x volume | Latency. (10-18/30)
8. **Guardrail matrix:** input/tool/output/ops, with a deterministic check for each. (10-18)
9. **Architecture versions log:** what broke, what changed. (10-26)

## 7. Presentation expectations and do/don't

- **Presenting (10-26/30):** start with a one-sentence problem, then the diagram. Expect peer and mentor challenges, e.g. "how do you validate classifier output?", "is dedupe heavy at scale?", "where is PII masked?", "why a code router and not a model?"
- **Pitch (10-26):** say why the solution is different, with numbers ("fixes 60% of credits at USD X").
- **Do:**
  - Analyse the data first and quantify everything.
  - Keep deterministic logic in code and test rule precedence.
  - Log every model input/output (10-16).
  - Attempt the architecture yourself; failing is fine (10-16).
- **Don't:**
  - Trust stakeholder claims or LLM conclusions without checking outliers.
  - Put policies in prompts or send raw PII to an LLM.
  - Let the LLM route, pay, or choose identity.
  - Say "Opus everywhere".
  - Start with low-level design.
  - Dump giant requirement docs on Claude.
- **Likely probes:** RAG vs Agentic RAG, browser to LLM risk, cross-customer tool arguments, skateboard MVP, model size for SQL, when to compact.

## Apply to SetuHaul

- **Outcome:** "exceptions rebooked within X min **while** guaranteeing zero double-booked dock slots and capacity limits."
- **Unit of analysis:** one driver exception, from report to confirmed slot.
- **Deterministic core:** a scheduling/capacity service owns slot search, hold and commit (the payment analogy). The agent proposes and explains. Prove no double booking with DB constraints and tests, not prompts.
- **Identity:** from the Cognito session, never from LLM arguments. Pydantic-validated tool arguments.
- **Guardrails and HITL:** layered guardrails, HITL for low-confidence or out-of-policy cases, LangSmith traces as the audit trail.
- **Docs to include:** framing canvas, myth/data table, constraints, L1 to L2 diagrams with a versions log, step/model/cost table, guardrail matrix.
