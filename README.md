# DockSaarthi: SetuHaul driver-exception and dock-rescheduling service

FDE Academy Mini Project 2 (SetuHaul Logistics). Drivers who are running late chat with DockSaarthi (English, Hindi, Hinglish, Punjabi) and get a dock slot that is never promised to anyone else.

> **Status: planning complete, awaiting architecture approval. No application code yet.**

## Where to start
| Doc | What |
|---|---|
| [CLAUDE.md](CLAUDE.md) | Working rules and context for AI-assisted development |
| [docs/LINKS.md](docs/LINKS.md) | All links and locations |
| [docs/00-HANDOFF.md](docs/00-HANDOFF.md) | Full project context, decisions, open items |
| [docs/architecture/06-approval-checklist.md](docs/architecture/06-approval-checklist.md) | The gate before building |
| [docs/architecture/04-solution-blueprint-v2.md](docs/architecture/04-solution-blueprint-v2.md) + [05 v2.1 changes](docs/architecture/05-blueprint-v2.1-changes.md) | Architecture (v2.1 overrides v2) |
| [docs/02-decision-register.md](docs/02-decision-register.md) | The brief's 13 decisions |
| [docs/loops/](docs/loops/) | Workflow (LOOP) specs + BUILD-LOOP |
| [docs/discovery/01-discovery-report.md](docs/discovery/01-discovery-report.md) | Problem, personas, metrics, data audit |
| [data/setuhaul/](data/setuhaul/) | Supplied data package (SQLite snapshot, 4 Aug 2026) |

## Planned stack
LangChain + LangGraph agent on AWS AgentCore · FastAPI on Lambda + API Gateway · React (Vite) on S3 + CloudFront · Cognito · Neon Postgres · Upstash Redis · OR-Tools CP-SAT allocator · LangSmith evals · CloudWatch audit · Terraform (ap-south-1) · docker-compose for local runs.
