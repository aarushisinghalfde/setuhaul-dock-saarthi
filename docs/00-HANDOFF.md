# DockSaarthi: complete hand-off (for a new Claude session)

Written **Sun 29 Nov 2026, 01:20 IST**. **Deadline: Sun 29 Nov 2026, 23:59 IST** (SetuHaul Mini Project 2, FDE Academy).

The repo is `github.com/aarushisinghalfde/setuhaul-dock-saarthi` (private). On the laptop it is at `C:\Users\AARUSHI\Workspace\setuhaul-dock-saarthi` (Windows, PowerShell, `.venv`).

Paste this file into the new chat, and attach or connect the repo folder. Inside the repo, the main docs are `docs/PROGRESS.md`, `docs/BUILD-REPORT.md`, `docs/architecture/ADRs.md` (ADR-001..022), `README.md` and `CLAUDE.md`.

---

## 0. How to work with the user (important)
- **Tokens are short.** Do the code changes yourself, give the user exact PowerShell commands, and ask for the output. Don't spend tokens rendering or inspecting UIs; ask the user for screenshots.
- **The user pushes.** You commit only if you have a shell. Never force-push. Use Conventional Commits. A push to `main` deploys to production automatically (see §3).
- **Secrets:**
  - never commit, print or paste them; the user must not paste bearer tokens either;
  - `.env*`, `*.tfvars`, `backend.*.hcl` and `DEMO-LOGINS.md` are git-ignored;
  - the E2E staff password goes only through `$env:E2E_STAFF_PASSWORD`.
- **Ask at real design forks:** multiple choice, with a recommended option.
- Test **on the live Sydney portal with live resources**, and aim for production-level accuracy.
- **Dashboard:** PayNest-like, minimal and non-repetitive.
  - Drivers see only short, localized facts (the slot plus the wait).
  - Reasons, traces, translations, confidence and model data are for staff/FDE only.
- **The LLM never picks or ranks slots.** It only understands the message and writes the wording. The engine decides deterministically: rules + ranking, with CP-SAT for batches. This is the mentors' hard rule.
- **Add-ons:** at the very end, ask the user which of the remaining optional brief add-ons to build.

## 1. What the system is
A driver tells SetuHaul they're late. DockSaarthi:
1. understands the message, in en / hi / Hinglish / pa;
2. recomputes the ETA, using a shared location and truck-route ETA when the driver shares it;
3. finds feasible dock slots with the deterministic engine;
4. offers up to 3 option cards; the driver taps **Hold**, then **Confirm**;
5. books atomically, so the same slot is never double-booked (proved with a 50-way race test);
6. escalates anything risky to a human.

Coordinators get a console: Control room (dock Gantt), Approvals, FYI, Tickets (take/reply/close), Conversations (full traces), Data alerts and Metrics.

**Exception tiers** (`config/exceptions.yaml`; code decides, the LLM can only escalate):
- **T0** normal;
- **T1** book and send an FYI;
- **T2** needs one-tap approval (10-minute hold);
- **T3** human ticket and hand-off. The agent goes silent while a person owns the conversation (the **Take** button sets `conversation.mode = HUMAN`).

**Decision confidence** (`agent/confidence.py`, `config/confidence.yaml`):
- a 0–100 score built from evidence penalties;
- bands: ≥80 auto, ≥60 FYI (T1), ≥40 approval (T2 `LOW_CONFIDENCE`), <40 ticket (T3 `low_confidence`);
- shown in console traces instead of "fail".

**Other rules:**
- **Changeover:** 10 minutes once, after the unload; no overflow. `SLOT_OVERRUN` is raised only when the unload alone exceeds the slot. Ranking weights: `extra_slots` 20, `idle_min` 1.0 (`config/scoring.yaml`).
- **Network:** the case study's 6 facilities / 32 docks are Jaipur (6) + Gurugram (3) from the snapshot, plus synthetic Mumbai sites FAC-SYN-01..04 (Bhiwandi 6, JNPT 5, Taloja 6, Turbhe 6). `config/places.yaml` holds 20 Mumbai landmarks used as truck positions.
- **Location:**
  - `POST /api/driver/location` uses Geoapify truck routing, or a labelled haversine estimate when there's no key (the current state);
  - results are stored in `location_snapshots`;
  - `latest_eta` plans on the later of the route ETA and the driver's ETA.
- **Models:**
  - `config/models.yaml` holds the catalogue;
  - the order is runtime-switchable through `settings_flags` (`llm_order`, `llm_canary_*`) via `/api/admin/flags`;
  - primary is **OpenRouter Gemini 2.5 Flash**, backup is OpenRouter Claude Haiku;
  - a rule-based understanding runs as a second opinion;
  - PII is masked by Presidio (`en_core_web_sm`) before the model sees it.

## 2. Stack and layout
- **Gateway:** FastAPI (`gateway/main.py`, `service.py`, `testruns.py`, `agent_client.py`) on **Lambda (container image)** + API Gateway HTTP API. It also serves the React build (`web/`, Vite + TS).
- **Auth:** Cognito with CUSTOM_AUTH (driver ID + 6-character trip code); staff use passwords; RBAC lives in `config/rbac.yaml`.
- **Database:** Supabase Postgres. Migrations are in `db/migrations` (004 agent_turns … 008 turn_confidence) and run with `python -m scripts.migrate`; the seed is loaded with `python -m scripts.load_seed`. Locally the system runs on SQLite or the Postgres in docker-compose.
- **Agent:** `agent/` (LangGraph-style nodes). `AGENT_MODE` = `inprocess` (current) or `agentcore`. `runtime.py` is the AgentCore entry point, deployed with `scripts/deploy_agentcore.py`.
- **Infra:** Terraform in `infra/terraform` (modules api, cognito, ecr, ssm, github_oidc, agentcore, budgets, alarms). The state lives in S3. Secrets are SSM parameters filled by `infra/scripts/put_secrets.ps1`.
- **Tests and evaluation:**
  - `pytest` (on Windows use `--basetemp=.pytest_tmp -p no:cacheprovider`, because the temp folder is locked);
  - `scripts/live_check.py` (normal day plus a spike day, edge cases, a 50-way race; runs on a fresh DB);
  - `scripts/e2e_live.py` (end-to-end against the live API);
  - `scripts/live_feed.py`:
    - `setup --pool <id> --region ap-southeast-2` creates Cognito users and trips;
    - `run --base <url>` sends real traffic;
  - the console **Test runs** CSV uploader (samples in `evals/samples/portal_test_*.csv`);
  - `evals/run.py --compare` and `evals/judge.py`;
  - all of them publish to the `eval_runs` table, which feeds Metrics → Testing.

## 3. Deployment: live in **Sydney, AWS account 055761214443 ("Sunlit")**
| Item | Value |
|---|---|
| Portal / API | **https://xvgvesw11e.execute-api.ap-southeast-2.amazonaws.com** (`/console`, `/driver`, `/api/health`) |
| Cognito pool / SPA client | `ap-southeast-2_H3FZOer8p` / `4fv9f5pn9t3bjvhvc9vvkgjqqc` |
| Lambda | `docksaarthi-pilot-gateway` · logs `/aws/lambda/docksaarthi-pilot-gateway` |
| ECR | `055761214443.dkr.ecr.ap-southeast-2.amazonaws.com/docksaarthi-pilot-gateway` |
| GitHub push role | `arn:aws:iam::055761214443:role/docksaarthi-pilot-github-ecr-push` |
| Agent bucket / runtime role | `docksaarthi-pilot-agent-artifacts-055761214443` / `…:role/docksaarthi-pilot-agentcore-runtime` |
| TF state | bucket `docksaarthi-tfstate-055761214443-ap-southeast-2` (`backend.sunlit.hcl`), vars `terraform.sunlit.tfvars` |
| Local env file | `.env.sunlit` (DATABASE_URL, OPENROUTER, LANGSMITH, CLOUDFRONT_SECRET; **no GEOAPIFY yet**) |
| AWS CLI | `--profile sunlit`, region `ap-southeast-2` (login uses `aws login`; Python needs `pip install "botocore[crt]"`) |
| Supabase | Sydney project (Data API **off**). The old Mumbai project is to be paused after cut-over |

- **CI/CD:**
  - `release.yml` runs on every push to `main`;
  - it calls `ci.yml` as its gate (python, web, postgres, terraform and secrets jobs);
  - it then builds and pushes the image, runs the DB migrations, rolls the Lambda and runs a smoke test;
  - repo **Variables** (not Secrets) set it to Sydney: `AWS_ACCOUNT_ID=055761214443`, `AWS_REGION=ap-southeast-2`;
  - the agent job runs only if the repo var `AGENTCORE_ENABLED=true`.
- **Terraform** runs from the laptop only. If the shell was reopened:
  ```powershell
  cd infra\terraform; $env:AWS_PROFILE="sunlit"; $env:AWS_REGION="ap-southeast-2"
  terraform init -backend-config=backend.sunlit.hcl -reconfigure
  $env:TF_VAR_cloudfront_origin_secret = (Select-String -Path ..\..\.env.sunlit -Pattern '^CLOUDFRONT_SECRET=(.*)').Matches.Groups[1].Value
  terraform plan "-var-file=terraform.sunlit.tfvars" -out=tfplan; terraform apply tfplan
  ```
- **Logins:** demo staff are `admin`, `neha` (Jaipur coordinator), `rohit` and `anita` (shift manager). Drivers sign in with a driver ID plus a trip code. The demo users were created by `python -m scripts.provision_cognito --pool ap-southeast-2_H3FZOer8p --region ap-southeast-2`; the codes and passwords are in the git-ignored `DEMO-LOGINS.md`. **Change the demo passwords before showing the system outside the team.**
- **Old account 665651551863 (Mumbai, `grnh4emkz6…ap-south-1`):** still running. Destroy it only after Sydney passes the live tests (assumed; confirm with the user).
- **Bedrock:**
  - blocked in the old account;
  - in Sunlit, Claude needs the Anthropic use-case (FTU) form submitted (Bedrock → Model catalog, Sydney), and Nova Micro is quota-throttled;
  - so the agent uses OpenRouter for now.
- **AgentCore:** the user chose to run the whole agent on AgentCore, but it is **not deployed yet**.
  - The org SCP denies `ec2:DescribeVpcs`, so use the **Public** network.
  - Deploy with `scripts/deploy_agentcore.py` (`AWS_REGION=ap-southeast-2`), or set `AGENTCORE_ENABLED=true`.
  - Then set `agent_mode=agentcore` in Terraform.

## 4. Live status (29 Nov 01:20)
Verified working live in Sydney:
- health (`auth: cognito`, real LLM);
- Control room Gantt;
- FYI (5), Tickets (6, with hand-off record and Take/Close);
- Conversations, with traces showing confidence chip, model, PII masking, options with reasons, and step timings;
- Data alerts (31);
- tier counts.
- Measured: p50/p95 turn time 2.7 s / 3.7 s; 96% understood by the model; model cost about $0.016 for 27 turns.

**Open bug (top priority): Metrics tab.**
- `GET /api/console/metrics` returns **500 INTERNAL**, with no traceback visible in CloudWatch.
- Fix in progress, **local and NOT yet pushed**:
  - `gateway/service.py`: each Metrics section (`live_measures`, `testing`, `ops_breakdown`) runs inside `safe()`, which logs the exception and returns `section_errors`; also added `log = get_logger(__name__)`;
  - `web/src/console/Metrics.tsx`: shows a load error and the failed sections instead of "Loading…" forever;
  - `web/src/styles.css`: table cells wrap, and buttons inside tables stay on one line (the "Ac/k" Ack button).
- Next actions:
  1. Push those 3 files.
  2. Reproduce the error locally against the Sydney DB (§6). The 500 probably comes from code outside the sections, such as `escalation_tickets` tier query, `read()` of `results/*.json`, or JSON serialization; find it from the traceback.
  3. Also check why `log.exception("unhandled")` in `gateway/main.py` isn't visible. The JSON log formatter (`common/logs.py`) may be dropping `exc_info`; make it include the traceback.

**Recently fixed and pushed:**
- `testruns.py` reused the variable `c` (driver context overwritten by the confidence dict);
- `live_check` gate now flags earlier free blocks only when the ranker itself would prefer them;
- `common/db.py` no longer wraps caller SAVEPOINT/ROLLBACK/RELEASE statements, which had broken the allocator's `alloc_pass` savepoint on Postgres.

**Temporary item:** `.github/workflows/ci.yml` has `continue-on-error: true` on the postgres job, added with the user's approval to unblock the Sydney cut-over. **Remove it** now that the postgres check passes (it was green on the last runs).

## 5. Remaining plan (in order)
1. Fix Metrics (above). Remove the CI `continue-on-error`.
2. Generate live traffic:
   ```powershell
   $env:AWS_PROFILE="sunlit"; $env:E2E_STAFF_PASSWORD="<staff pw>"
   python -m scripts.live_feed setup --pool ap-southeast-2_H3FZOer8p --region ap-southeast-2
   python -m scripts.live_feed run --base https://xvgvesw11e.execute-api.ap-southeast-2.amazonaws.com
   ```
   Then upload `evals/samples/portal_test_full.csv` and `portal_test_mumbai.csv` in console → Metrics → Engineering → Test runs. Run `python -m scripts.e2e_live` against the Sydney URL (check `-h` for its arguments).
3. Run the evaluations and publish them: `python -m evals.run --compare` (Gemini vs OpenRouter Haiku; Gemini so far 27/28 pass, p50 1.2 s) and `python -m evals.judge`. Make sure `PUBLISH_DATABASE_URL` points at the Sydney DB.
4. Optional, if time allows: add a Geoapify key to `.env.sunlit`, then rerun `put_secrets.ps1 -EnvFile .env.sunlit -Region ap-southeast-2`. Deploy AgentCore. Bedrock Claude once the FTU form is approved (`haiku_au` in `llm_order`).
5. **Build:**
   - impact measures (ETA error vs gate-in, first option accepted, waiting reduced, a before/after table);
   - rules-first model routing;
   - a Control room facility picker for the Mumbai sites;
   - a general UI polish (the user finds spacing and gaps "immature").
6. Tear down the old Mumbai account and pause the Mumbai Supabase project, after the user confirms.
7. **Deliverables (brief):**
   - Problem Definition Sheet + data audit (`audit/*.sql`);
   - the 13-decision register;
   - prototype README with pinned versions;
   - scenario run (`scenarios/run.py`, ends in escalation);
   - integrity proof (race test + negative control);
   - client readout (plain language, for the Head of Ops and the warehouse planner);
   - update PROGRESS / BUILD-REPORT / ADRs / README;
   - record the demo.
8. Ask the user about the remaining add-ons.

## 6. Useful commands
```powershell
# health
curl.exe -s https://xvgvesw11e.execute-api.ap-southeast-2.amazonaws.com/api/health
# recent Lambda logs
aws logs tail /aws/lambda/docksaarthi-pilot-gateway --since 5m --region ap-southeast-2 --profile sunlit --format short | Select-Object -Last 30
# run console code locally against the Sydney DB (reproduce server errors)
$env:DATABASE_URL = (Select-String -Path .env.sunlit -Pattern '^DATABASE_URL=(.*)').Matches.Groups[1].Value
python -c "import os,json; from common.db import DB; from gateway import service; c={'username':'neha','role':'coordinator','facility_ids':['FAC-JAI-01'],'sub':'x'}; print(json.dumps(service.metrics(DB(os.environ['DATABASE_URL']), c), default=str)[:400])"
# tests (Windows temp-folder workaround)
python -m pytest -q -p no:cacheprovider --basetemp=.pytest_tmp
ruff check .
# force the Lambda onto a specific image tag (= commit sha)
aws lambda update-function-code --function-name docksaarthi-pilot-gateway --image-uri 055761214443.dkr.ecr.ap-southeast-2.amazonaws.com/docksaarthi-pilot-gateway:<sha> --region ap-southeast-2 --profile sunlit
```
Check the exact `DB(...)` constructor in `common/db.py` before relying on the one-liner above.

## 7. Known gotchas
- **Windows:**
  - `AppData\Local\Temp\pytest-of-AARUSHI` is locked, so use `--basetemp`;
  - the Cognito trigger packaging folder can lock too (rename it, or use `attrib`);
  - closing PowerShell loses the `$env:` variables.
- **SSM:** Terraform creates placeholder SSM parameters (`ignore_changes = [value]`) and `put_secrets` fills them. Always run Terraform **first**: if `put_secrets` runs first, Terraform fails with `ParameterAlreadyExists` and `terraform import` won't work (a chicken-and-egg problem with `local.ssm_names`). The fix is to delete those parameters, apply, then rerun `put_secrets`.
- **Health check:** the `"region":"ap-south-1"` in `/api/health` is a settings label and not the real region; fix the label if the user wants.
- **Org SCPs:** the region lock (Sydney only), `ec2:DescribeVpcs` deny, and Budgets deny policies (`BudgetsSpendLimitDenyBedrockUsage` is not attached).
- **Postgres:** it aborts the whole transaction on any error, so every write in `common/db.py` runs inside savepoint `w`. Never wrap caller savepoint statements.
- **Bundle files:** `docksaarthi*.bundle`, `.pytest_tmp/`, `.vscode/` and `results/*.json` are untracked noise. Add them to `.gitignore`.
