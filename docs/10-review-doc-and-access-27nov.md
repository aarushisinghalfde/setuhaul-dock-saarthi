# Review doc and access check (27 Nov 2026, ~18:30 IST; from a parallel chat)

**Review doc (Claude Doc):** "DockSaarthi: Flowchart, HLD & LLD (review draft v1)": https://claude.ai/artifact/8Wz9SDYkp8THnJZzssFwAU
- **Contents:** flowcharts A (driver flow), B (booking states) and C (contention + swap); HLD L1 diagram, principles, trust boundaries; LLD (modules, data model, capacity rules, transactions, graph, API, guardrails, gates, latency).
- **Open items (8 contradictions between v2 and v2.1):** squeeze, lane toggle, CP-SAT priority, timeouts, turn cap, dedupe key, hard-coded demo times, AgentCore deploy. **These are now resolved** by the consolidated `architecture/HLD.md` + `LLD.md` (v2.1 overrides v2).
- **7 assumptions** (Neon, Upstash, hold 180 s, contention window, Presidio, SPA auth library, API routes): **closed in LLD §14**, except Presidio (pending the PII decision).

## Access status (as recorded then)
| Item | Status |
|---|---|
| PC folder `C:\Users\AARUSHI\Workspace\setuhaul-dock-saarthi` | Granted; device shell worked (Linux VM, 9.8 GB disk, 2.8 GB RAM) |
| Data package | In repo `data/setuhaul/` + brief PDF |
| Device shell tools | git, Python 3.10, uv, Node 22. Missing: Python 3.12, Docker, Terraform, AWS CLI, sqlite3, psql, ruff, gitleaks |
| Network (device shell + cloud workspace) | **Blocked** for pypi, npm, GitHub, HashiCorp, AWS, OpenRouter, LangSmith. Enable Claude network access, then start a new chat |
| Cloud workspace | Python 3.12, Docker 29, psql 16, Node 22; no Terraform/AWS CLI; installs refused |
| Git | No commits; origin set; commits need delete permission in the folder (git lock files) |
| GitHub connector | Not linked |
| AWS / Neon / Upstash / LangSmith / OpenRouter | Signed out in the built-in browser; access unverified |
