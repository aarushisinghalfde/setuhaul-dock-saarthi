# DockSaarthi (setuhaul-dock-saarthi)

FDE Academy Mini Project 2: **SetuHaul Logistics**. DockSaarthi is a conversational service for drivers who are running late. It reschedules dock appointments and proves that capacity stays correct when many drivers want the same slot.
**Deadline: Sun 29 Nov 2026, 23:59 IST.**

## Start here
- `docs/LINKS.md`: **every link and location** (repo, local paths, LMS lessons, reference repos, verified sources).
- `docs/architecture/HLD.md` + `docs/architecture/LLD.md`: **consolidated current design (living). Update both after every decision.**
- `docs/00-HANDOFF.md`: full context. It covers working rules, the brief, data findings, mentor guidance, decisions, accepted review changes, open questions and next actions. **Read it first.**
- `docs/discovery/01-discovery-report.md`: Phases 0 and 1 (problem, personas, metrics, assumptions, edge cases).
- `docs/architecture/02-solution-blueprint-v1.md`: architecture v1. It was reviewed; v2 must apply HANDOFF §6.
- `docs/architecture/03-options-matrix.md`: options labelled "course" or "also available", with benefits and drawbacks.
- `docs/course-notes/A–E`: digests of 31 class transcripts.
- `docs/reviews/R1–R3`: CTO, staff engineer and security/SRE reviews.
- `data/setuhaul/`: the supplied data package. The SQLite snapshot is from 4 Aug 2026. Treat it as evidence, not truth.

## Working rules (from the user)
1. Work in phase gates: discovery → requirements → architecture options/ADRs → multi-agent review → **user approval** → slices → tests/evals → security → deploy → pilot → handoff. **No application code until the user approves the final plan.**
2. **Ask the user questions throughout**, multiple choice. Label each option "Recommended in course" or "Also available", with benefits and drawbacks. Raise better alternatives when you find them.
3. Write workflow/LOOP `.md` files (`docs/loops/`) before development. Map every flow first.
4. Never claim something works without evidence. Keep docs current. Keep secrets out of git. Get approval before paid or destructive cloud actions.

## Repo hygiene and local-first (user rule, 27 Nov)
- **Keep the repo and commit history clean:**
  - small, meaningful commits using Conventional Commits (`feat:`, `fix:`, `docs:`, `test:`, `chore:`, `infra:`), each one building and passing tests;
  - work on feature branches (`feat/s1-capacity`, …) and merge into `main` only when green, squashing WIP;
  - no WIP, debug or "fix typo" noise on `main`;
  - never commit secrets, `.env`, Terraform state, `node_modules`, build output or large generated files;
  - ask the user before every push.
- **Local first:** decide, build and **evaluate everything locally** (docker-compose: postgres, redis, gateway, agent runner, web; tests, race test, scenario run, evals). Move to the next slice or to any cloud deploy **only after the local evaluation passes** and the user has seen the numbers.
- Every number quoted in the docs is recomputed by `scripts/evidence.py`. Synthetic data comes from a seeded generator (`generator/generate.py`, seed 42).

## Non-negotiables (course and brief)
- **The LLM never allocates capacity.** Feasibility, ranking, holds and commits are deterministic code. Hold and confirm come from the driver tapping a button; the LLM has no write tools.
- Identity comes from the verified Cognito token. Tools are built with the identity closed over (`make_tools(token)`). The model never passes driver or shipment IDs.
- No double booking is enforced at the database level, with a concurrency test that includes a negative control.
- Evals start from real failures. Use LangSmith traces, a golden set, code checks and an LLM judge with rubrics. Measure faithfulness against tool outputs.
- AgentCore runtime must be **Python 3.12**. Never put `.env` in a deploy zip.

## Decided stack (see HANDOFF §5 and §7 for what is still open)
- **Agent:** LangChain tools + LangGraph on AgentCore.
- **API:** FastAPI on Lambda + API Gateway, with EventBridge warmers.
- **Web:** React + Vite, static on S3 + CloudFront (OAC).
- **Region:** ap-south-1 (Mumbai), with a new Cognito pool there.
- **Languages:** English, Hindi, Hinglish, Punjabi. Profile language plus script auto-switch; facts come from i18n templates.
- **Team:** solo.
- **Infra:** Terraform, plus docker-compose for local runs.
- **RAG:** none (dropped). Policy answers come from the `facility_rules` table via SQL tools.
- **LLM layer:** LangChain `init_chat_model`, so OpenRouter and Bedrock are a config switch in `config/models.yaml`.
- **Auth:** Cognito.
- **Tracing and evals:** LangSmith.
- **Audit:** CloudWatch audit events.
