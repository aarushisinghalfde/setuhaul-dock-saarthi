# A. Mini Project 2 (SetuHaul): what the course sessions said directly

Sources: the 6 transcripts listed at the end. Dates are session dates. "SD" is Sameer Dubey (lead mentor). "TA" is the FDE Manager/TA (Aditya).

## 1. Requirements, expectations, deliverables, grading

- **Expectation (SD, 11-05):** apply *everything taught so far*. You are "judged on how much you can use and make it more and more realistic". Step one is to work out where AI actually fits. Do not put AI into everything.
- **Problem framing (SD, 11-05):** SetuHaul is an Indian B2B logistics company. Trucks miss their dock slots because of breakdowns, traffic or an unresponsive driver, and a missed slot can mean waiting overnight. Numbers given: 280-360 loads a day; 6 destination facilities with 32 dock doors in total; 190-240 receiving appointments a day (these come from all carriers, not only SetuHaul); 15-25 driver exception messages a day; about 5 ops coordinators per shift.
- **Parties (11-05):** dispatcher, driver, the SetuHaul coordinator, the warehouse coordinator, and the customer/destination. Journey: shipment planned, then driver and truck assigned, appointment booked, travel, gate/yard, dock, unload.
- **Core deliverable (SD, 11-05):** a *scheduling logic* that finds the next best slot inside the driver's time window under the constraints. The approach is open: deterministic, an operations-research scheduling algorithm, or other. Each facility has its own slot windows. Docks are typed (heavy, reefer, standard), as shown in the facility day-chart table.
- **Recommended build order (SD, 11-05):** first build a tool that gives the human coordinator more power through the algorithm. Only after that, turn the process into an agentic flow. Evals and guardrails are an "integral part".
- **Data (SD, 11-05):** a rich document comes with the brief, including an ER diagram that SD will not explain. You must understand the data and follow its constraints. You may add tables if they are needed ("think like an FDE sitting with the DBA team").
- **Sample input (11-05):** "Tire damage near Neemrana, ~90 min late, can I get something after 7? I also have another pickup." You are expected to *invent more such cases*.
- **Language (SD, 11-05):** reply in the driver's own language (Hindi, South Indian languages). Detect the language *deterministically* with script ranges or regex. Do not call an LLM to detect language on every turn.
- **Human in the loop (SD, 11-05):** escalate to a human when the agent cannot handle a case or the case is urgent. Example: an urgent SetuHaul truck needs a 5pm slot that another SetuHaul truck already holds. The agent should ask the coordinator to approve swapping the two trucks. Once slot data exists, the warehouse coordinator is no longer needed in the loop.
- **Scope (SD, 11-05):** intentionally open ("solve 3-4 things or the entire stack"). Ideas: proactive live updates ("you're late, your slot will be missed, let me get you a new slot").
- **Auth is mandatory (SD, 11-05):** "Without this you don't have an API, you just have a demo."
- **Grading signals from MP1 (SD, 10-04):** "even if you had made a sample algorithm you would have got full marks" (said about deterministic vs LLM). "+1 extra mark for great teamwork", given when each member owned and demoed one part.

## 2. Feedback on MP1 presentations (10-03, 10-04)

**Format**
- Present to a persona: business lead/CEO, CTO, end user, finance lead or ops head. Say why you chose them and tailor the pitch. A CEO pitch must be business-centric (SD, 10-03).
- A timer ran. No explicit limit was stated; slots were roughly 10-25 minutes including Q&A. Flow: problem, then why it matters, then live demo, then Q&A. SD cut long problem recaps short ("I know the problem already, move to thought process", 10-04). Presenters should have cameras on (10-03).

**Scored well**
- Data-backed prioritisation: weighted ranking, RICE, a rupee value per problem, and "can it run without us from next Monday" (10-04, "this is good").
- Picking one issue for the MVP (10-04).
- Rules-based, event-driven flows that act. Example: a WhatsApp confirmation of slot and address sent automatically on "ready to ship", with a retry and alternative slots, and no model involved. SD: "great job… this is what I was really expecting" (10-04).
- A WhatsApp exchange nudge after a return was classified (10-04).
- A cost framework per run, a confusion matrix against expected labels, negative test cases (network drop), and a clarification email sent to the FDE delivery team (10-03, 10-04).
- Keeping the solution simple so the client's own developers can maintain it (10-04).

**Criticised (common mistakes)**
- An LLM doing bulk analysis, classification or recommendation. "LLM is just a decision engine", and it costs too much at scale (10-03, 10-04).
- Trusting an LLM's self-reported confidence score ("it's next-token prediction… no one will accept your solution"). Routing to a human on a 0.75 LLM threshold counts as weak guardrails (10-03, 10-04).
- Generic escalation. Define *which* failures go to a human. "A wrong classification is fine, a wrong conversation is not" (10-03).
- No duplicate-message prevention (10-03).
- No explicit success criteria or failure criteria (10-03).
- Insight without action. Missing were a prescriptive dashboard, action points and impact metrics (10-04).
- LLM-written text recommendations, or the LLM choosing the next best action. That choice belongs to an SME or human, backed by a dashboard (10-04).
- Guessed categories or hypotheses with no data behind them. Do your own data mining; don't just accept the client's list (10-04).
- Bold claims such as "returns from 31% to 5%". Present them as hypotheses (10-04).
- Ignoring scale ("75 customers today, 7,750 tomorrow"; "3M rows") (10-03, 10-04).
- Passing the whole DB result to the LLM (10-04).
- Using an LLM where a rule-based flow already works (the Swiggy "where's my order" example) (10-04).

**Principle stated repeatedly (SD, 10-04):** use an LLM for only two things: (1) replacing a human interaction and (2) taking a decision. Build the deterministic solution first, then optimise it with an LLM. Start from the North Star metrics.

## 3. Technical recommendations

- **Request path (SD, 11-05):** frontend (Gradio/Streamlit), then backend `api.py`, then `authentication.py`, which verifies the Cognito JWT's signature, issuer, expiry, client and token type. `sessions.py` maps customer_id (the Cognito `sub`) to session_id in Redis with a TTL. `history.py` loads and saves JSON message history. `agent.py` runs the tool loop. The user's ID must flow through to every tool and DB row.
- **Cognito setup (11-05):** user pool of type "traditional web app" with email sign-in and self-registration. Enable username+password auth on the app client (forgetting this broke the live demo). `.env` needs region, user pool ID, client ID, client secret, the Redis URL and the AWS profile. SECRET_HASH is an HMAC of email plus client ID, keyed with the client secret.
- **Backend placement (11-05):** the class demo had Gradio call AgentCore directly. It then returned 401 until the Cognito variables were added to AgentCore's environment. The ideal is a separate FastAPI backend.
- **AgentCore deploy (TA, 11-05):**
  - zip the code with `compress.py`, use an S3 source and Python **3.12** (3.14 failed), with entry point `runtime.py`;
  - set environment variables in Advanced config, never as a `.env` in the zip; inbound HTTP;
  - IAM auth works for AWS callers; use JWT/Cognito for web users;
  - IAM user with an inline policy on the runtime ARN, an access key, then `aws configure --profile`;
  - an OpenRouter model such as Gemini 2.5 Flash is fine for a demo.
- **Other layers (SD, 11-05):** rate limiting and retries (Cloudflare), PII protection (Presidio), model routing (LiteLLM), database RLS (Supabase/Neon), guardrails, observability, and workflow engines (LangGraph, Temporal). Redis is a cache, not a database. Load balancing and replication are DevOps work.
- **Evals (TA, 10-30 and 11-02):**
  - LangSmith LLM-as-judge with a rubric, scored pass/fail or graded;
  - map only the fields needed (e.g. `input.query`, `output.answer`) to save tokens;
  - a tool-correctness evaluator needs the full input and output plus a filter on tool runs;
  - attach evals at checkpoints such as "confirmed with the user before booking";
  - run evals on a testing environment first, not on production;
  - custom dashboard metrics such as tool calls per trace; Locust for synthetic load; Grafana/OTel as alternatives.
- **Event-driven agents** are coming in later sessions and fit proactive "you'll miss your slot" messages (SD, 10-03).

## 4. Explicit "do not" warnings

- Don't use an LLM for language detection on each turn (11-05).
- Don't let an LLM do the scheduling, analysis or classification over bulk data (10-03, 10-04).
- Don't trust LLM confidence scores for routing (10-03, 10-04).
- Don't escalate everything to a human (10-03).
- Don't put `.env` or secrets in the deploy zip (11-05 TA).
- Don't use Redis as the system of record (11-05).
- Don't make unbacked numeric claims (10-04).
- Don't leave AWS services running; credits burn (11-02).
- Don't ship without auth (11-05).

## 5. Assumptions mentors allowed

- Add tables or data beyond what is provided (11-05).
- An open-ended scope you choose yourself (11-05).
- Synthetic data, including LLM-generated data with expected labels ("take 10,000 fake reviews", 10-04).
- Simulated channels such as a WhatsApp simulator (10-04).
- Hypotheses are fine if labelled as hypotheses (10-04).
- Username+password without OTP was used in the class demo, though SD calls OTP the "bare minimum" for real apps (11-05).
- A Gradio-to-AgentCore shortcut for the demo (11-05).
- Warehouse coordinator replaced by slot data (11-05).

## 6. Open questions and contradictions

- **Deadline** was not given in class ("conveyed separately", 11-05). A student proposed about 20 Nov. Confirm the 29 Nov date in the official brief.
- **Group or individual?** SD said "I think it'll be a group project… not sure" (11-05).
- On 10-03 SD called SetuHaul an "inventory project" whose APIs and data already exist ("you don't have to assume anything"). On 11-05 it is a dock-appointment exception agent with an open scope. Follow 11-05 and the document.
- **Database:** SD said "for the project better use Supabase" but also warned about Supabase costs and auth limits, and recommended Neon. The class used SQLite. Pick one and justify it.
- **Auth:** Cognito vs Supabase auth; OTP vs the password demo.
- **Evals:** the TAs taught LLM-as-judge, while SD says LLM scores can't be trusted. Use deterministic checks for scheduling invariants and an LLM judge only for conversation quality, tone and language.
- "Prove no double booking", Strands and the 29 Nov due date do **not** appear in these transcripts. Check them against the written brief.
- No presentation time limit or persona has been set for MP2 yet.

---
Files read fully (100%): 2026-11-05 Tech Mini Project 2 Brief (4,918 lines); 2026-11-05 TA Assistance (2,322); 2026-11-02 TA Assistance (2,674); 2026-10-30 TA Assistance (1,958); 2026-10-03 Mini Project Presentation (2,094); 2026-10-04 Mini Project Presentation (4,758).
