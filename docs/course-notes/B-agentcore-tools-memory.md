# B. AgentCore, Agent Loop, Tool Design, Memory: Course Notes

Source: FDE Academy recordings (instructor Sameer Dubey). Notes are paraphrased and tagged with the session date.
**I read all six transcripts in full** (VTT cue lines stripped, every line read): 10-06 Tool Calling 1; 10-08 Tool Calling 2 ("Design tools like an FDE"); 10-11 Memory 1; 10-31 "Agent Core 1" (really LangSmith evals + guardrails, with AgentCore only announced); 11-03 Agent Core 2 (the deploy); 11-04 "Basic Agentic Loop" (really IAM user + boto3 invoke + Redis).

> **Not in these transcripts. Get these from the repo or the AWS docs:** `/ping` and the port; `invoke_agent_runtime` parameter names; `runtimeSessionId` rules; Cognito code (planned for 11-04 but the session ran out of time); `sessions.py`/`authentication.py` internals; Strands code; the literal URL `github.com/sameerzz/kiosk-agent-core` (the transcript says only the "kiosk Agent Core" repo, git clone/pull). "Closure" is never said, but `make_tools(token)` below is that pattern.

## 1. AgentCore deployment

**What it is (11-03)**
- A vertically integrated AWS "harness": Bedrock runtime/compute plus a model gateway (OpenRouter-like), built-in tools (MCP server, Gateway and policy, Browser, Code Interpreter, web search), managed short-term, long-term and episodic memory (or bring your own Redis), identity, observability, and CloudWatch.
- Strands Agents is AWS's LangChain alternative. No Strands code was shown.
- A "harness" is anything the agent integrates with to get work done. The LLM only suggests a call, and your code or the harness executes it (10-06).

**runtime.py contract (11-03)**
- Layout: `api.py` (driver: exposes `/chat`·`/invocations`, does auth) → `agent.py` (tool loop) → `tools.py` → `database.py` (SQLite).
- `runtime.py` is the **entry point**. It sets the SQLite path, does `from api import app`, and runs it.
- `app.py` (the Streamlit frontend) is **not** zipped. The 11-03 demo hard-coded a default session ID in `api.py`.

**Zip deploy steps (11-03, 11-04)**
1. `compress.py`: pip-installs `requirements.txt` into the package, excludes `.env` and `.gitignore` files, and writes `dist/kioskruntime.zip`.
2. Console → Bedrock AgentCore → Agents → Host agent. Source: **Upload to S3** (the ECR route is only for Docker images).
3. **Python 3.12.** The default is 3.13 or 3.14, and leaving it there is the #1 failure (it shows up as a Pydantic import error).
4. Entry point `runtime.py`. Use the default micro-VM, which is the cheapest.
5. Role: "Create new role" with the default policy. IAM-user logins sometimes couldn't create it, and the advice was to use root.
6. Inbound auth: IAM.
7. Env vars: `OPEN_ROUTER_API_KEY` (exact spelling), `OPEN_ROUTER_MODEL` (e.g. Gemini 2.5 Flash; a malformed slug fails), `REDIS_URL` (11-04). The idle timeout was set to about 15 min.
8. Create → **Test agent** with "hi".
- To redeploy: **Update** → re-upload the zip → **re-select 3.12** and the entry point.
- Keep the S3 bucket in the runtime's region.

**IAM (11-03, 11-04)**
- A role has a **trust policy** (who can use it) and a **permission policy** (what the compute can reach). DevOps usually writes these, but you must understand them.
- Caller: create an **IAM user** (not a role; that was a common mistake). Give it an inline JSON policy that allows `bedrock-agentcore:InvokeAgentRuntime` with Resource = the runtime ARN **and** the endpoint ARN.
- Access key: choose "CLI" when running locally and "third-party service" when hosting elsewhere (e.g. Vercel).
- `aws configure --profile kiosk`, then check with `aws sts get-caller-identity --profile kiosk`. Restart the terminal after installing the CLI.
- Use one service user per backend, and grant it the microservices it needs. The end customer is never this IAM user.

**Inbound auth: IAM vs JWT (11-03, 11-04)**
- **IAM**: only AWS principals that hold the policy can invoke, and there is no public URL. It suits internal/B2B apps (e.g. an HR bot) and not customer-facing ones.
- **JWT**: the public or customer-facing option. It was deferred and not demonstrated.
- Target architecture: customer → frontend → backend (holds the IAM creds) → runtime.
- The customer authenticates separately: Cognito was planned, with Supabase as an alternative. Keep authentication separate from the business DB.

**invoke_agent_runtime (11-04)**
- `invoke_agent_core.ipynb`: `boto3.Session(profile_name="kiosk", region=<yours>)` → `bedrock-agentcore` client → `invoke_agent_runtime(...)` with the runtime ARN, endpoint qualifier `DEFAULT`, a generated session ID, and the prompt payload.
- For the ARN, copy only the part **before** `/runtime-endpoint/...` as a plain string, and don't duplicate the suffix. Getting this wrong gave "invalid service name" and "not authorized" errors.
- Free accounts were in ap-southeast-2, and you must use your own region.
- Without session and history wiring, each call is stateless.

**CloudWatch and known failures (11-03, 11-04)**
- Path: CloudWatch → Log Management → the agent's log group → **latest stream** → read the traceback. Do this on any 500 error or timeout.
- Known causes:
  - Python ≠ 3.12
  - misspelled or missing env var
  - bad model slug
  - Redis URL lacking `redis://` (use Upstash's **TCP** endpoint)
  - stale zip without `history.py`
  - wrong ARN, region or user policy
  - notebook kernel not set to the venv, or boto3 missing
- "Max agents / quota exceeded" on a new account is an account block, not a region problem. Upgrade the plan (add a card) or open an AWS support ticket (about a week). Sign up as a student/learning account to get credits.

**Cost (11-03)**
- Pay-as-you-go: compute wakes per request.
- AgentCore's management layer has a baseline of about ₹300–400/month, plus S3 and other services.
- **Set a spend limit and alerts, and delete idle agents.** The instructor was burned by a forgotten cluster.

## 2. Backend, auth, session ownership, history

**The flow to implement in every app (10-08, 10-11, 11-04)**
1. Sign in → the backend issues a token and stores token→user_id in Redis with a TTL (e.g. 3600 s).
2. It returns the token in an **HttpOnly cookie** (the `Set-Cookie` header). Streamlit `session_state` is demo-only.
3. Each request carries the token. The backend resolves the user_id (`/me` in the demo) and returns **401** on failure (`raise_for_status`).
4. History key = user_id + thread_id. Keep token / user_id / thread ID distinct.
5. **Pass the token/user context down to the tools AND the history.** The instructor says this "session ID down to tools" step is what most interviewees miss (11-04).

**Binding the customer to tools (10-08, 10-31)**
- `session_tools.make_tools(token)` builds the `Authorization: Bearer <token>` header internally and returns the tool list. The tools close over it, and the LLM never sees or supplies the identity.
- The token travels in `chain.invoke({...}, config={"configurable": {"login_token":…, "user_id":…}})`, not in tool args.
- **Never make `customer_id`/`user_id` a tool argument.** Otherwise "show orders of customer 110012" works.
- The instructor calls this "idempotency/authentication". His use of "idempotency" here means identity binding, not retry-safety.
- No global `headers` dict in production (10-08).

**Decoupling (10-08)**
- Load the LLM, prompt, chain, tool list and tool loop **once** at import (`shop_tools.py`, `session_tools.py`).
- The per-request `chat()` in `app.py` handles only the query, history and token. Rebuilding the LLM or chain per request costs about 2 s.
- Wrap the tool loop in **RunnableLambda** so it is traceable in LangSmith. Use `ChatPromptTemplate` with `MessagesPlaceholder("history")`.
- Serve with `uvicorn app:app --port …`. The Streamlit frontend POSTs to `/chat`.

**Redis history (10-11, 11-04)**
- Dicts live in one instance's memory, and the load balancer sends returning users to other instances, so history is lost. Use shared storage.
- `redis_memory.py`:
  - `save_message`: `message_to_dict` → `json.dumps` → `rpush` to the key `<app>:chat:<user_id>[:<thread>]`.
  - `load_history`: `lrange(key,0,-1)` → `messages_from_dict` → `InMemoryChatMessageHistory`.
  - Pass `history.messages`, not the object.
- Push human and AI messages **separately**. Serialization is cheap and unavoidable.
- Upstash Redis free tier. Don't share one URL across people.

## 3. Tool design ("design tools like an FDE")

**Mechanics (10-06)**
- The loop: LLM → `AIMessage.tool_calls` → **your Python executes** → `ToolMessage` → LLM.
- Repeat `while response.tool_calls`. Append the AIMessage *before* its ToolMessages.
- Dispatch by name through a `tool_repo = {name: tool}` dict: `tool_repo[c["name"]].invoke(c)`.
- `llm.bind_tools([...])`. With `@tool`, the **docstring is injected into the prompt automatically**.
- Always send tool output back to the LLM for a curated answer; never show raw output.

**Docstrings and arguments (10-06, 10-31)**
- Each docstring states what the tool does, **when to call** it, **when not to**, each argument with its type and an example, and the return type.
- Validate arguments and outputs with **Pydantic or TypedDict schemas**.
- Tools wrap existing backend REST APIs (any language; test in Postman). Add an abstraction layer so a base-URL change doesn't touch every tool.
- Don't dump datasets into the prompt. Give scoped tools (the "button").

**Patterns and failure modes (10-06, 10-08)**
- Calls can be independent or parallel (threads are on your side) or sequential (order details → location).
- **Ordering bug** (refund issued before cancel): put precondition checks inside the write tool.
- **"Cancel twice"** (result lost, then a retry): make writes truly **idempotent**.
- **Context loss**: summarization drops ToolMessages. Don't compress the active turn's tool results.
- On a bad or not-found ID, return a clear error message so the LLM can relay it. Add a "recent orders" tool rather than asking users for IDs.

**Read vs write and guardrails (10-31)**
- Read tools may be bound to the LLM. **Never bind high-stake write tools.** The LLM emits an intent, and **deterministic code** validates and executes it.
- If a write tool must be bound, use HITL (confirm twice) and/or **staging tables** promoted after approval.
- Business rules (e.g. order > 500 needs approval) are if/else checks before the write, not prompt text.
- Verify state or checkpoints before the bot claims "done", to prevent false confirmations.
- Prompt injection can't be prevented, so limit the actions. Politely refuse when no tool or RAG context was used.
- Preference order: deterministic code → backend config → regex PII masking → LLM classifier last. Guardrails add live latency, and evals run on traces in batch.
- Tool count wasn't discussed beyond allow-listing.

## 4. Memory (10-11, 11-03)
- **Short-term**: the active thread's messages in Redis. Keep only the last 10–20 in cache, because cache is expensive.
- **Long-term**: older messages in Postgres (recommended first; millisecond reads), RAG over past chats, knowledge graphs for user facts, and summarization on overflow. Postgres was left as homework.
- Login sessions and chat history go in separate Redis keyspaces.
- Framework support: LangChain `InMemoryChatMessageHistory`; LangGraph checkpointer (the only persistent framework piece the instructor uses); AgentCore managed memory or bring your own Redis.

## 5. Libraries, models, repos
- Libraries: `langchain`, `langchain-openai` (`ChatOpenAI` → **OpenRouter** with cohort keys), `langchain_community` (DuckDuckGo), `httpx`, `redis`, `fastapi`/`uvicorn`, `streamlit`, `boto3`, AWS CLI, LangSmith.
- Python **3.12**. Miniconda venvs.
- Models: Gemini 2.5 Flash (default), GPT-4o-mini.
- Repos:
  - the instructor's public `session_2` repo (10-08/10-11)
  - the "kiosk Agent Core" repo (11-03/11-04, later updated with Redis and `history.py`)
  - Update both with `git pull origin main`.
- Demo API: "Hopscotch" shop on Vercel (`/me`, `/cart`, `/orders`).

## 6. Do / Don't
- DO set Python 3.12, entry point `runtime.py`, and the exact env var names. Check CloudWatch first.
- DO derive the user from the token server-side. DON'T put any customer or driver ID in tool args.
- DO pre-load the LLM, chain and tools once. DON'T rebuild them per request.
- DO keep history in Redis by user and thread. DON'T use dicts or globals in production.
- DON'T bind dangerous write tools. Run writes deterministically with checks, HITL or staging.
- DON'T ship `.env` in the zip or share keys in class (a shared key was drained within an hour). Set spend limits.

### SetuHaul mapping (my inference, not taught)
- The LLM proposes a slot. Deterministic `reserve_slot()` runs capacity checks, an atomic conditional write and an idempotency key. That is how you prove no double booking.
- Bind the driver ID from the Cognito JWT via a `make_tools(claims)` closure.
- Runtime inbound auth: **JWT** for external drivers. Use IAM only for backend→runtime calls.
