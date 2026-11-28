# C. Observability, Evals, Guardrails, Prove-It-Works (course notes)

Sources (all read in full):
- 2026-10-22 Tech: Observability (Sameer Dubey) [OBS1]
- 2026-10-24 Tech: Evals and Guardrails, = monitoring/dashboards [OBS2]
- 2026-10-27 Tech: Evals and Guardrails Continued = evals [EVAL]
- 2026-11-02 Advance Session: eval gates, cost, pilot pitch (Nitish Galat) [ADV]
- 2026-10-10 IITM-P: Structured Outputs and Function Calling = really prompting + LangChain chains (Aashutosh Mishra) [SO]
- 2026-10-03 IITM-P: Rapid Prototyping and Operational Dashboards (Aashutosh) [RP]

Not covered in these six files: Microsoft Presidio, "metric cards", a dedicated guardrails lecture (it was promised for the next session), Pydantic and function-calling code (promised for the day after 10-10), and AWS Strands/AgentCore/Cognito.

---

## 1. Observability

**Three failure classes, each with its own kind of metric [OBS1]**
- *Operational* problems happen at the box boundary: slow, unreachable, auth failures, Redis out of memory, cost/"tokenomics". Fix: operational metrics (latency, error rate, cost).
- *Application-internal* problems happen inside the tool loop: wrong tool, unnecessary tools, hallucination, quantity mismatch (asked for 10, saved 1). Fix: **evals** (LLM-as-judge, deterministic code, precision@k/recall@k/NDCG for retrieval).
- *Adversarial* problems: "ignore your prompt", order of 100 coffees. Fix: **guardrail metrics**. The demo app saved a 12,000 order even though the prompt said not to ("exception enforcement disabled"). A prompt rule is not enforcement; detect breaches and alert.

**Vocabulary [OBS1, OBS2]**
- Log = plain running commentary. Instrumentation = recording your own metrics (latency, tool name, arguments, tokens) inside the logs.
- Every log line needs **user ID + request ID**.
- Trace = one round trip of the service. Span = a meaningful sub-step inside it. LangSmith calls spans "runs", and the parent trace is also a run. What counts as a trace depends on your vantage point (app vs LLM).
- OpenTelemetry needs four things: a service name (resource), where to export (an exporter, e.g. console or LangSmith), which spans to observe, and how logs link to operations. LangSmith auto-instruments LangChain components. Anything outside LangChain (Redis, rule code) needs custom spans. Langfuse was called the industry standard for non-LangChain stacks.
- Don't search logs first. Logs are the "garage". Go dashboard → spike → that trace [OBS1, OBS2].

**LangSmith setup [OBS1, OBS2]**
- `.env`: `LANGSMITH_TRACING=true` (value casing caused trouble in class; 10-24 said lowercase), `LANGSMITH_API_KEY`, `LANGSMITH_PROJECT=<name>`.
- EU-region accounts must also set `LANGSMITH_ENDPOINT` to the EU URL.
- A config file that hard-disables tracing silently stops all traces. Restart the app after any `.env` change.
- Trace filters: status (success/error/interrupted), run type (llm/tool/chain/prompt), model name, metadata.

**Monitoring tab vitals [OBS2]**
- Trace count, trace latency **P50/P90/P99** (the median or percentile is recomputed per time bucket and plotted), trace error rate (errored traces / traces per bucket), LLM count and latency, total cost, **cost per trace** (bucket cost / traces), input vs output tokens (output is pricier), tokens per trace. Group by metadata such as model name to split cost per model.
- What P99 means: if P50 and P90 are fine but P99 is huge, you have outliers. Aim to keep **P95** under control (P99 rarely is). Target depends on user expectations.
- The default dashboard covers vitals only (doctor's stethoscope). Build layered custom dashboards on top (the X-ray).

**Custom ratio charts [OBS2]**
- Dashboards → + → Chart → metric type **Ratio**.
- Tool calls per trace = count(run type = tool) / count(`is_trace = true`).
- Tool calls per LLM call = count(run type = tool) / count(run type = llm).
- Gotchas: remove the chart-level group/filter, a ratio shows as % by default, and widen the time window.
- Online-evaluator feedback scores appear at the bottom of Monitoring; chart them via the feedback filter; alert on thresholds [EVAL].

**Method: work back from failures, not dashboards first [OBS2, EVAL]**
- Basic dashboard → spot errors/high cost/high P90 → collect those traces → note issues (timeout, sequential tools, endless loop) → group into **5 groups** → derive metrics:
   - **Input**: info entering each layer: chain/LLM input size, input tokens per LLM call, tokens per trace.
   - **Trajectory** (trace level): execution per request: LLM calls per trace, tool calls per trace, repeated-tool rate.
   - **Decision**: what the model chose: per-tool usage rate, traces with no tool call, wrong-tool cases.
   - **Dependency**: where time goes (external APIs/tools): tool latency P50/P90 by tool.
   - **Technical outcome**: did it finish: trace success/failure rate, infinite loops.
- Homework (10-24): Locust → errors → classify into 5 groups → custom dashboards.

**Load testing with Locust [OBS1, OBS2]**
- Swarm config: start users, ramp-up per second, target host/port. Demo surfaced ~21% failures and an 8 s tool timeout.
- Use a locustfile with scripted multi-turn conversations to simulate real chats. Burns tokens; keep runs small.

## 2. Evals

**Core loop [EVAL]**
- Never design evals on day 1. Start from real failures, work backwards; loop (eval fires → traces → new eval) on every new feature.
- Evals judge LLM behaviour (decisions, tool sequence, output). A trace can finish error-free and still be wrong.
- Case study (very close to SetuHaul): **Nurture Boss** (AI books apartment tours). Failures: promised a non-existent virtual tour, wrong date, and **on "change my appointment" created a new booking instead of rescheduling**.
- The fix is an **ideal path**: check_booking → ask user → check_slots → ask user again → reschedule. The derived eval: "before reschedule_tool is called, was there an explicit user yes?" Check via keyword or LLM; report % of reschedule calls preceded by confirmation. Idempotency was mentioned in passing.

**Procedure [EVAL]**
1. Manually review ~20-40% of beta traces (LLM can help).
2. Label: **acceptable / not acceptable / insufficient evidence**. (last = answer not backed by a tool call).
3. Group failures by taxonomy (5 groups). 4. Write ideal sequence; find break. 5. Fix, then derive eval metric. Humans stay in the loop; user feedback covers unsampled traffic.

**Judges [EVAL]**
- **LLM-as-judge** and **deterministic code**. Decision models suit yes/no checks.
- **Rubrics**: "correct" is too open-ended, so split into criteria (factually correct, evidence-supported), score each, weight to an overall. One eval metric = a set of rubric items = the judge's system prompt with explicit pass/fail conditions.
- Cost: send judge only input/output, not whole trace; cheap judge model.
- **Online** evals score live traces (LangSmith: New → Evaluator → LLM-as-judge; OpenAI-compatible endpoint; set feedback key e.g. `accuracy`; sampling rate). **Offline** evals run a **golden dataset** of question → ideal tool sequence → answer pairs (for RAG, add evidence docs) against the app and compare.

**Eval gates per box [ADV]**
- Walk every box in the architecture and ask whether it needs an eval and what the number is. Map each gate to the problem statement; drop evals serving no stated problem.
- Example gates: PII leaks = 0%; classification accuracy ≥95%; bounce rate during payroll week (baseline 24.8%); prompt injection caught; repeat incidents caught; no stale knowledge-base answers; faithfulness ≥90%; bad drafts (bias, hallucination, harm) caught; P95 latency at peak (19 s observed → target ~3 s); cost per run ≈ $0.02.
- Split the dataset into a slice per gate, e.g. 1,327 misrouted tickets and 101 tickets with PII.
- Use plain code where you can (unit-test style: known labels vs model output, dedupe checks). Use Ragas/DeepEval for RAG. Use **promptfoo** in CI/CD: 30-50 test cases with ideal answers, an LLM judge, and the build fails on a model or prompt change. BERT toxicity classifier as alternative judge.
- Keep the LLM swappable (logic in code/harness).

## 3. RAG evaluation (two angles) [ADV, OBS1]
- **Retrieval**: did it pull the right document for the question? (instructor called it "correctness").
- **Groundedness/faithfulness**: did the answer follow that document, or the model's own knowledge? Always check both.
- Ragas metrics: faithfulness, answer relevancy, context precision, context recall. Ragas is the "vitals" of RAG [OBS2]. Retrieval metrics mentioned: precision@k, recall@k, NDCG, plus ROUGE/BLEU [OBS1].
- Stale-KB risk: without an effective date, a June question gets answered with July's rules.

## 4. Guardrails
- **Where they sit:**
  - Input: PII gate first in the pipeline, before normalising; prompt-injection screening; reject empty or out-of-scope input; accept only approved labels.
  - Tool/action: enforce limits in code, not the prompt.
  - Output: hallucination, bias, harm, "bad draft" checks [ADV, SO, OBS1].
- **Prompt-level** guardrail = the "do not" section, e.g. "do not promise a refund" or "don't invent data" [RP, SO]. Necessary, not sufficient.
- **Forced sequences/checkpoints**: "I never rely on prompts, I rely on sequence." Use LangGraph checkpoints for booking (check slot → ask → confirm) and rescheduling (separate agent per flow; rules + LLM) [EVAL].
- **Approval gates**: amounts over 500 need approval [EVAL]. Sensitive cases (salary not received) go straight to a human [ADV]. Store human-resolved edge cases as "learned memory" [ADV].
- Security depth: the FDE covers roughly 20-30% (prompt injection, red-teaming). Specialists own CVE work [ADV].

## 5. Prove it works: cost and pilot pitch [ADV]
- Baseline: $90,640/mo for 42 FTE plus tools, ÷ 15k tickets ≈ **$6/ticket** (~$6.45 with credits). That is the number to beat.
- AI pilot: about $96 of model/embedding cost plus about $420/mo infra, plus a one-off team of about $11k. Show the one-off cost, the run cost, and the **payback period**, not just the API cost.
- Pitch: map each stakeholder's ask (CEO/CFO/Head of Support) → what the data shows → the solution → the cost.
- Other cost levers: fewer boxes means less latency and cost, so use one DB (Postgres + pgvector) for cache, vectors and structured data. Tune semantic-cache cosine threshold (0.90-0.95) on pilot data.
- Model choice: start the MVP on the best model, then step down per component and measure the impact. A cheaper model can save about 70% [OBS2].
- "Everything in AI is a demo until evals are done."

## 6. Structured outputs and prompting [SO, RP]
- Prompt components (any order; use 4-6): **role/persona, task, context, output format, tone, guardrail**.
- Zero-shot suits simple tasks. Few-shot locks format/labels (less hallucination) but costs tokens and authoring time; the model copies the example pattern (add "Reason" → it outputs reasons). CoT for multi-step calculation; ask for a metric|formula|calculation|result table to make reasoning auditable.
- LangChain chain = prompt template + LLM + **structured output parser** (JSON, no metadata). Sequential chains feed output N into N+1; each step may use a different LLM; reusable prompt templates.
- Interview/presentation answer structure: definition → cost consideration → complexity consideration → example with the trade-off. Keep it short.

## 7. Operational dashboards (rapid prototyping) [RP]
- Prompt for a Streamlit dashboard. Specify role, synthetic CSV schema and row count, **KPI cards**, **dynamic filters**, charts (let the model pick the chart type), "all KPIs and charts update when filters change", and "clean, professional, presentation-ready". Run with `streamlit run app.py` (or `python -m streamlit run app.py`).
- Standing style rules go in a system prompt; set soft/hard token budgets. Cursor for prototypes, VS Code for production.

## 8. Grading/presentation expectations and do/don't
- None of these files gives an explicit grading rubric for Mini Project 2. The closest is the ADV capstone format. Expected deliverables [ADV]: the built pipeline, evals with numeric gates per box, cost per unit vs the human baseline, and a stakeholder-mapped pilot pitch. Presentations were about 15 min each.
- DO: start from failures; label traces; write the ideal path; enforce critical steps in code or graph; trace with request and user IDs; show P95, error rate and cost per trace; build custom ratio charts; tie every eval to the problem statement.
- DON'T: trust prompt-only rules for limits or confirmations; read raw logs first; build evals on day 1; send whole traces to judges; over-depend on one model; show AI cost without people cost or payback.

## SetuHaul mapping (my synthesis)
- Ideal path: get_appointment → propose slots from the deterministic scheduler → explicit driver confirmation → reschedule (an atomic update of the same booking ID, never create+create).
- Evals: confirmation-before-write rate = 100%; new-booking-on-reschedule = 0; deterministic double-booking check over all write traces plus a concurrent Locust run; tool calls per trace; P95; cost per resolved exception.
