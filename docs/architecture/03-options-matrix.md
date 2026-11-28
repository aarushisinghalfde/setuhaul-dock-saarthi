# Options Matrix: Decide Together

Label key: **[Course]** = recommended or taught in the course · **[Also]** = also available.
★ = my current pick (provisional until the reviews come back and you decide).

## D1. Agent framework
| Option | Benefits | Drawbacks |
|---|---|---|
| **[Course] LangChain tool loop (kiosk repo) on AgentCore** ★ | Exactly what was taught and deployed in class; kiosk code to reuse; LangSmith traces it automatically | Plain loop; enforcing the order of steps is our own code |
| [Also] Strands Agents (AWS) on AgentCore | AWS-native, little code, built-in Bedrock/OpenRouter; your earlier pick | Never taught; LangSmith needs OpenTelemetry wiring; new learning under deadline |
| [Also] LangGraph on AgentCore | Enforced step sequences and checkpoints (the mentor's "sequence over prompts"); human-in-the-loop interrupts | Taught *later* in the course; extra learning curve |

## D2. Enforcing the conversation order
| Option | Benefits | Drawbacks |
|---|---|---|
| **[Course] Prompt + tool docstrings** | Simplest | Mentor: "a prompt is obeyed maybe"; this was the bug in the 24 Nov class |
| [Also] Code-enforced stage machine with gated tools ★ | Deterministic; testable; matches "rely on sequence" | About 3 hours of extra code |
| [Also] LangGraph graph | Same guarantees as a framework feature | See D1 |

## D3. LLM provider and model
| Option | Benefits | Drawbacks |
|---|---|---|
| **[Course] OpenRouter: Gemini 2.5 Flash** (and GPT-4o-mini) ★ compare both | Used in class; cheap, fast; one key, many models | Data leaves AWS; an extra vendor |
| [Also] Amazon Bedrock (Claude Haiku / Nova) | Stays inside AWS; IAM, no extra key; strong tool use | Model access request may take time; LiteLLM or ChatBedrock wiring |
| [Also] Model routing with LiteLLM (cheap model for chat, stronger one for hard cases) | Mentioned in class (layer 5); good cost story | More moving parts; only worth it with eval evidence |

## D4. Database (system of record)
| Option | Benefits | Drawbacks |
|---|---|---|
| **[Course] Neon Postgres** ★ (mentor recommended over Supabase) | Free; real Postgres; **exclusion constraint makes overlap impossible**; row-level security available | Free tier sleeps and has connection limits; migration from SQLite |
| [Course] Supabase | Postgres + auth + row-level security + dashboard | Mentor warned about cost and auth limits; overlaps with Cognito |
| [Course/Also] SQLite (as shipped) | Zero migration; class used it | Single writer; no constraint for time overlap; breaks on AgentCore (`/tmp` resets) |
| [Also] Amazon RDS / Aurora Serverless | All on AWS | Cost; setup time |

## D5. Concurrency and no-double-booking mechanism
| Option | Benefits | Drawbacks |
|---|---|---|
| [Course] Unique index per slot (already in the DB) | Exists | Misses time overlap (75-minute unloads), holds, expiry |
| [Also] Postgres `EXCLUDE` on (dock, time range) ★ | Database-level guarantee; easy to prove with a 50-way race test | Postgres only; needs the btree_gist extension |
| [Also] `SELECT … FOR UPDATE` row locks / advisory locks | Familiar | Correct only if every code path locks properly |

## D6. Slot model
| Option | Benefits | Drawbacks |
|---|---|---|
| [Course/brief] Fixed slots, 1 booking per slot | Matches the brief and the seed data exactly | 75-minute unloads don't fit 60-minute slots, so the overrun spills silently |
| [Also] Free time intervals ★ (slots used as start grid) | Real unload durations; no hidden spill | Departs from "one slot, one booking"; needs explaining |
| [Also] Slot + consecutive-slot reservation (a long unload takes 2 slots) | Keeps the slot language; still exact | Wastes capacity (a 75-minute load takes 120 minutes) |

## D7. Allocation algorithm
| Option | Benefits | Drawbacks |
|---|---|---|
| **[Course] Simple deterministic rules / scoring in YAML** ★ + FCFS baseline | Mentor: "basic algorithm is enough"; explainable | Not optimal |
| [Also] OR-Tools CP-SAT | Brief's further reading; optimal within a time limit; impressive | Learning plus modelling time; harder to explain |
| [Also] OptaPlanner / Timefold | Mentor mentioned students used it | Java; heavy |

## D8. Hold model
| Option | Benefits | Drawbacks |
|---|---|---|
| Short hold on pick (2–5 min) ★ | Protects scarce capacity; clear UX | The driver may lose an option they saw but didn't pick |
| Hold all options shown | Driver-friendly | Locks capacity in spikes |
| No hold; check at confirm | Simplest | More "that slot just went" moments |

## D9. Chat history and memory
| Option | Benefits | Drawbacks |
|---|---|---|
| **[Course] Redis** (Upstash free) ★ | Taught; fast; TTL | Not a system of record (fine) |
| [Also] AgentCore Memory | Managed, AWS-native | Not taught; API learning |
| [Also] Postgres table | One less service | Slower; not the taught pattern |

## D10. Authentication
| Option | Benefits | Drawbacks |
|---|---|---|
| **[Course] Cognito user pool + JWT checks + session ownership** ★ | Mandatory per mentor; taught step by step | Setup gotchas (USER_PASSWORD_AUTH, secret hash) |
| [Course] + email/SMS OTP | Mentor: OTP is the "bare minimum" for real apps | SMS costs; email OTP is free |
| [Also] Supabase auth / Clerk | Faster UI | Not the course path |

## D11. Backend API hosting
| Option | Benefits | Drawbacks |
|---|---|---|
| **[Course] Front end calls AgentCore via a backend holding the IAM user** (class: Gradio app) | Exactly taught | Where the backend runs is open |
| [Also] AWS App Runner (FastAPI container) | AWS; simple; HTTPS | About USD 5+/month while running |
| [Also] Lambda + API Gateway (Mangum) | Free tier; AWS | Cold starts; 29 s API Gateway limit |
| [Also] Render / Railway / Vercel functions | Free/fast setup | Outside AWS (weaker "on AWS" story) |

## D12. Web UI technology
| Option | Benefits | Drawbacks |
|---|---|---|
| **[Course] Gradio / Streamlit** | Taught; fastest | Looks generic; weak for a Gantt dashboard and mobile chat |
| [Also] React (Vite) + Tailwind + shadcn/ui ★ | Eye-catching, mobile-first, real dashboard | More code (AI-assisted); needs hosting |
| [Also] Next.js on Vercel | Full-stack option; easy deploy | Heavier than needed |

## D13. Observability and evals
| Option | Benefits | Drawbacks |
|---|---|---|
| **[Course] LangSmith** (traces, monitoring, custom charts, LLM-as-judge, datasets) ★ | Taught in depth; graded | Free-tier trace limits |
| [Course] + CloudWatch (AgentCore logs) ★ | Taught for debugging; "on AWS" audit | Not for evals |
| [Also] RAGAS / DeepEval / promptfoo | Mentioned in class; promptfoo can fail CI on regressions | RAGAS only makes sense with RAG |
| [Also] Langfuse / Arize Phoenix | Open-source alternatives | Not taught |

## D14. RAG
| Option | Benefits | Drawbacks |
|---|---|---|
| No RAG ★ | Honest: every fact is a database row; shows FDE judgement ("do you really need RAG?") | No RAG metrics to show |
| [Also] Small policy/SOP RAG (facility rules, driver FAQ) + RAGAS (faithfulness, context precision/recall, MRR) | Ticks your checklist item 14 | 4–6 hours; RAG not yet taught; risks a "solution looking for a problem" |

## D15. PII protection
| Option | Benefits | Drawbacks |
|---|---|---|
| **[Course] Presidio** | Taught (layer 4) | Weak on Indian names; heavy dependency |
| [Also] Regex for Indian phone, licence, vehicle registration + Presidio fallback ★ | Covers the actual fields in our data | Names not covered, but drivers don't send other people's names |

## D16. Driver channels
| Option | Benefits | Drawbacks |
|---|---|---|
| **[Course] Mobile-friendly web app** ★ | Mentor: enough | — |
| [Course] Telegram bot | Mentor: easy, if you really want | About 2 hours |
| [Also] WhatsApp (Twilio sandbox) | Realistic | Sandbox only; about 1–2 hours; first thing to drop |

## D17. UI-building helper for development (your item 7)
| Option | Benefits | Drawbacks |
|---|---|---|
| [Also] Built-in frontend-design skill (already available here, no install) ★ | Zero install risk | Generic guidance |
| [Also] shadcn/ui CLI + MCP from GitHub | Ready components | Must vet the repo, permissions and network access before installing |
| [Also] Other GitHub UI skills / MCPs | Possibly richer | Supply-chain risk; vet each one first |

## D18. Language support
| Option | Benefits | Drawbacks |
|---|---|---|
| **[Course] Script/regex detection + LLM replies in that language** ★ | Mentor-specified; cheap | Hinglish written in Latin script is harder to detect |
| [Also] LLM-detected language | Handles Hinglish | Mentor said no (cost per turn) |
