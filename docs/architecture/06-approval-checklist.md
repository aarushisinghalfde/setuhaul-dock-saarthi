# Architecture Approval Checklist (Phase 4 gate)

Approve to start the build. Anything you leave unticked becomes a question before building starts.

## Scope and product
- [ ] Problem, personas and the 13 success gates (discovery report §1.5 + v2 §2.4)
- [ ] P0 scope F1–F14 (v2 §2.1), P1/P2 lists, the cut order (v2.1 §G) and the "never cut" list
- [ ] Languages: English, Hindi, Hinglish, Punjabi; profile language + script auto-switch; facts from code placeholders
- [ ] Persona: one core pitch plus a section each for Ops Head, CTO, CEO, warehouse planner, driver

## Capacity and integrity
- [ ] Slot model: single slot, or consecutive slots for long loads on normal docks; **squeeze dropped (roadmap)**
- [ ] **D4 long-load lane (90-min slots)**; normal loads may use it only when no long load needs it (flagged)
- [ ] **CP-SAT allocator** (2 s) + greedy fallback; objective in plain words; replay compares CP-SAT vs greedy vs FCFS
- [ ] **Coordinator-approved atomic swap** (SHP1014 ↔ SHP1013 demo)
- [ ] Hold 180 s (tap), confirm (tap), lazy expiry frees claims, sweeper every 1 min, system hold 10 min for approved allocations
- [ ] Changeover 10 min as a **planning buffer** (overflow-only); overlap checked on unload intervals
- [ ] Legacy seed bookings flagged plus data alerts; shared DB clock
- [ ] Race test (10/50 concurrent, partial overlap, self-replace, swap) + **negative control**

## Agent
- [ ] LangGraph graph (v2 §5.1): the LLM is used only in `understand` and `respond`; routing and writes are code
- [ ] Read-only tools closed over identity; no ID arguments; taps are the only writes
- [ ] Models: Gemini 2.5 Flash (OpenRouter) vs Claude Haiku (Bedrock ap-south-1) via `init_chat_model`; timeouts 8 s / 6 s; deterministic fallback
- [ ] No RAG; policy answers from `facility_rules`; faithfulness evaluated against tool outputs
- [ ] Human-approval triggers list (decision register D12)

## Security and operations
- [ ] Cognito (Mumbai, no self-sign-up, PKCE, driver/coordinator groups); trip gate; deny-by-default RBAC
- [ ] API reachable only via CloudFront (secret header + JWT authorizer); internal agent routes need AWS_IAM + driver JWT
- [ ] PII regex masking before the LLM and logs; injection heuristics; loop and turn caps; rate limits
- [ ] Audit: Postgres `audit_log` (insert-only) + CloudWatch audit events + LangSmith; one `request_id`
- [ ] Kill switch; AWS Budgets 5/10/20 USD; OpenRouter cap USD 5; teardown after grading

## Platform
- [ ] Region **ap-south-1**; Terraform (S3 state + lockfile) for everything except the agent; agent via the class zip script
- [ ] FastAPI on Lambda + API Gateway (+ EventBridge warmers/sweeper); React SPA on S3 + CloudFront (OAC)
- [ ] Neon Postgres (pooled) + Upstash Redis; docker-compose for local parity
- [ ] LangSmith tracing + evals; CloudWatch logs, metric filters, alarms

## Evals and deliverables
- [ ] Failure journey: v0 → labelled failures → evals → guards → v1 scorecard (3–4 stories)
- [ ] Golden set (~24 cases incl. 4 languages and adversarial); code checks + LLM judges + RAGAS faithfulness
- [ ] Deliverables map (v2 §9): PDS + audit SQL, decision register, prototype + README, `run.py` scenario run, race test, client readout, deck

## Plan
- [ ] Timeline (v2 §10) with S0 skeleton first and **feature freeze Sun 14:00**
- [ ] Prerequisites before S0:
  - (a) build environment working: free disk on C: and restart the desktop app, or enable network in the cloud workspace;
  - (b) GitHub connector linked, or you clone the repo yourself;
  - (c) AWS account + profile for ap-south-1; Bedrock Claude Haiku access requested in ap-south-1;
  - (d) Neon, Upstash, LangSmith and OpenRouter accounts and keys ready (kept in `.env` / SSM, never in chat).
