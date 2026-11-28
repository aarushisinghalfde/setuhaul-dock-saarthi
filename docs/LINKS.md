# DockSaarthi: Links and Locations (single reference for every chat)

Last updated: Fri 27 Nov 2026, 18:15 IST. **Deadline:** Sun 29 Nov 2026, 23:59 IST (LMS: "Mini Project 2, Due on 29 Nov, 11:59 PM").

## Our repo and local folders
| What | Link / path | Notes |
|---|---|---|
| **Project repo (GitHub, private)** | https://github.com/aarushisinghalfde/setuhaul-dock-saarthi | All development goes here. Clean history, Conventional Commits, ask before push |
| **Local clone (user's PC)** | `C:\Users\AARUSHI\Workspace\setuhaul-dock-saarthi` | Initial commit `8f02828` pushed 28 Nov 09:17 (user) |
| Course transcripts (about 100 .txt) | `E:\FDE\Rec Trs` | `YYYY-MM-DD - Title.txt`; re-request folder access in each new chat |
| Other course folders | `E:\FDE\{Agentic Core AWS Session, archive, assignment, Recording Transcripts, Recruitment Buddy, Sorted}` | Not yet read |
| `C:\Users\AARUSHI\Workspace\paynest` / https://github.com/aarushisinghalfde/paynest | — | Different project; **use only as the UI reference** (`web/`: React+Vite, theme.jsx, Chat/Dashboard/Review/Console pages) per the user, 27 Nov 19:45 |

## Readable docs viewer
| What | Link |
|---|---|
| **All repo docs rendered (sidebar, search, Mermaid diagrams)** | https://claude.ai/artifact/5FupruHz3RbQYJPZQvdwW9 (private to the owner; republish after doc changes) |

## claude.ai Project ("capstone-project"), docs under `claude/docksaarthi/`
| Doc | Purpose |
|---|---|
| `00-HANDOFF.md` | **Start here** (section 9b = next-chat steps) |
| `LINKS.md` | This file |
| `01-discovery-report.md` | Phase 0+1 |
| `02-solution-blueprint-v1.md` | Superseded by v2/v2.1 |
| `03-options-matrix.md` | Course vs also-available options |
| `04-solution-blueprint-v2.md` + `05-blueprint-v2.1-changes.md` | Architecture (v2.1 overrides v2) |
| `06-approval-checklist.md` | **Gate before building** |
| `07-decision-register-draft.md` | The brief's 13 decisions |
| `08-loops-all.md` | 12 workflow LOOPs + BUILD-LOOP |
| `09-comparison-paynest-discovery.md` | Reference-checklist comparison |
| `10-review-doc-and-access-27nov.md` | Review doc (flowcharts/HLD/LLD) link + access status (from a parallel chat) |
| `11-auth-rbac.md` | Authentication + RBAC spec |
| **`PROGRESS.md`** | **Progress tracker (phase, blockers, decisions needed, next action)** |
| `brief-conformance.md` | Line-by-line check against the brief (8 gaps found → fixed) |
| `UI-SPEC.md` | UI spec: PayNest web patterns reused + 13 improvements; screens, theme, tech |
| `PRD.md` | Requirements, user stories (G/W/T), traceability matrix |
| `ADRs.md` | 13 architecture decision records |
| `IMPLEMENTATION-PLAN.md` | Milestones M0–M9, dependencies, backlog, cost estimate, risk register |
| `eval-plan.md` | Evaluation layers, golden set, evaluators, failure journey, **PII plan** |
| **`HLD.md`** | **Consolidated high-level design (living)** |
| **`LLD.md`** | **Consolidated low-level design (living), incl. open decisions §14** |
| `12-human-assisted-booking.md` | Driver→human contact + staff assisted booking (engine ranks, LLM explains) |
| `course-notes/A–E` | Transcript digests |
| `reviews/R1–R5` | CTO, staff engineer, security/SRE reviews (2 rounds) |

The same files live in the repo under `docs/` (blueprints, checklist and comparison under `docs/architecture/`; loops under `docs/loops/`; the decision register at `docs/02-decision-register.md`).

## Assignment inputs
| What | Where |
|---|---|
| Project brief PDF | Repo `docs/SetuHaul_Project_Brief.pdf` (also LMS lesson below) |
| Data package (SQLite snapshot 4 Aug 2026, schema SQL, dictionary, guide, ER PNG) | Repo `data/setuhaul/` (original: `SetuHaul_Data_Package.zip`) |

## FDE Academy LMS (sign-in needed; opened in the desktop app's built-in browser)
| Lesson | URL |
|---|---|
| Project brief PDF (Week 14) | https://learn.fde.academy/v3/myaccount/course/233235/lesson/2582285?lesson=2582285&section=546852&class_id=658090&actualClassId=658090 |
| 24 Nov MP doubt-clearing video (has a **Transcript** button) | https://learn.fde.academy/v3/myaccount/course/233235/lesson/2608334?lesson=2608334&section=546852&class_id=658090&actualClassId=658090 |
| Same video (Week 17 listing) | https://learn.fde.academy/v3/myaccount/course/233235/lesson/2610206?lesson=2610206&section=552679&class_id=658090&actualClassId=658090 |
| 12 Nov Mini Project 2 Q&A video | https://learn.fde.academy/v3/myaccount/course/233235/lesson/2610201?lesson=2610201&section=552562&class_id=658090&actualClassId=658090 |
| Earlier first link from the user (opened at login) | https://learn.fde.academy/v3/myaccount/course/233235/lesson/2581873?lesson=2581873&section=546852&class_id=658090&actualClassId=658090 |

**Tip:** on video lessons, click **Transcript**; the text is in the `.ant-drawer-content` element. PDF lessons render as page text.

## Course reference code and cases
| What | Link | Notes |
|---|---|---|
| Kiosk AgentCore reference repo (class pattern) | https://github.com/sameerzz/kiosk-agent-core | Cited in the MP2 post-read: Cognito → api.py → sessions/history (Redis) → agent.py → tools.py closures → database.py; runtime.py for AgentCore |
| FDE case template (method reference) | https://github.com/niti007/paynest-support-discovery | Discover → Diagnose → Architect → Solutionise; reference checklist only |
| AWS AgentCore resources (post-read) | https://aws.amazon.com/bedrock/agentcore/resources | |
| Cognito JWT verification (post-read) | https://docs.aws.amazon.com/cognito/latest/developerguide/amazon-cognito-user-pools-using-tokens-verifying-a-jwt.html | The 5 checks |
| Cognito secret-hash fix (post-read) | https://www.repost.aws/knowledge-center/cognito-unable-to-verify-secret-hash | |
| boto3 `invoke_agent_runtime` (post-read) | https://docs.aws.amazon.com/boto3/latest/reference/services/bedrock-agentcore/client/invoke_agent_runtime.html | |

## Facts verified on the web (27 Nov) that drive decisions
| Fact | Source |
|---|---|
| AgentCore regions: **ap-south-1 Mumbai supports Runtime but not AgentCore Evaluations/Policy**; Stockholm has only Gateway/Identity/Memory | https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/agentcore-regions.html |
| **App Runner is closed to new customers** (from 30 Apr 2026); AWS recommends ECS Express Mode | https://docs.aws.amazon.com/ja_jp/apprunner/latest/dg/apprunner-availability-change.html |
| Terraform AWS provider has `aws_bedrockagentcore_agent_runtime` (zip/code config was an open issue) | https://awsfundamentals.com/terraform/bedrockagentcore · https://github.com/hashicorp/terraform-provider-aws/issues/45040 |
| CDK AgentCore constructs (alternative, not chosen) | https://docs.aws.amazon.com/cdk/api/v2/docs/aws-cdk-lib.aws_bedrockagentcore-readme.html |

## Brief's further reading
- Building effective agents (Anthropic): workflows vs agents; start simple.
- SQLite partial indexes: how `ux_active_appointment_per_slot` works.
- OR-Tools CP-SAT (Google): job-shop scheduling, which maps to trucks and docks.
- ATRI 2024 truck driver detention research: context only, not SetuHaul data.

## Accounts and services to set up (keys go in `.env` / SSM, **never in chat or git**)
| Service | Use |
|---|---|
| AWS account, region **ap-south-1** | Cognito, Lambda, API Gateway, AgentCore, S3/CloudFront, CloudWatch, SSM, EventBridge, Bedrock (Claude Haiku access request) |
| Neon (Postgres) | System of record |
| Upstash (Redis) | Chat history, rate limits |
| LangSmith | Tracing, evals |
| OpenRouter | Gemini 2.5 Flash (USD 5 key cap) |
| GitHub connector on claude.ai | Was not linked during the build (28 Nov); code reaches the user's clone as a git bundle |

## Build artifacts (28 Nov 2026)
| What | Where |
|---|---|
| Build summary + numbers | `docs/BUILD-REPORT.md` (project: `claude/docksaarthi/BUILD-REPORT.md`) |
| Phase commits | `main` on top of `8f02828`; tags `m0` scaffold · `m1` capacity · `m2` allocator · `m3` gateway · `m4` agent · `m6` web · `m7` evals · `m8` infra |
| Git bundle for the user's clone | `C:\Users\AARUSHI\Workspace\fde python\docksaarthi-v3.bundle` (use the newest; older bundles can be deleted) |
| Evidence | `results/`: `race_10.json`, `race_50.json`, `race_negative_control.json`, `scenario_run.json`, `scenario_transcript.md`, `replay.json`, `eval_report.json`, `eval_report_v0.json`, `langid_eval.json`, `eta_slip_eval.json` |
| Demo data for the UI | `web/src/mock/fixtures.json` (recorded from the real engine) |
| Infra (not applied) | `infra/README.md`, `infra/terraform/`, `infra/scripts/` (dry-run by default) |
