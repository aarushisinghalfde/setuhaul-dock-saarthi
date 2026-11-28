# DockSaarthi infrastructure (ap-south-1)

> **Nothing here has been applied.** No AWS resource exists yet. Every script is dry-run by default, and
> `apply.sh` only runs a reviewed plan after you type a confirmation phrase.

## What maps to what
| Architecture piece (HLD) | Terraform / script |
|---|---|
| State: S3 bucket, versioned, encrypted, native lock file | `terraform/bootstrap/` (apply once), `backend.hcl` |
| Driver + staff identity: Cognito user pool, groups `driver/coordinator/shift_manager/admin`, SPA client (PKCE, no secret), CUSTOM_AUTH triggers, staff SMS MFA | `modules/cognito` (+ `scripts/package_cognito_triggers.sh`) |
| SPA: private S3 + CloudFront (OAC), SPA rewrite function, security headers/CSP, `/api/*` to the API with a secret origin header | `modules/web`, `scripts/deploy_web.sh` |
| Gateway: Lambda container (FastAPI + Mangum, Presidio), HTTP API, JWT authorizer, `/internal/*` with AWS_IAM, throttling, access logs | `modules/api`, `modules/ecr`, `docker/Dockerfile.lambda`, `scripts/build_push_gateway.sh` |
| Warmers (5 min), hold sweeper + contention tick (1 min) | `modules/scheduler` (EventBridge Scheduler) |
| Logs (14 days), metric filters (audit events, slot taken, escalations, refused logins), alarms, SNS email | `modules/observability` |
| Secrets as SSM SecureString (placeholders in Terraform; values via script, never printed) | `modules/ssm`, `scripts/put_secrets.sh`, `common/secrets.py` |
| Agent: AgentCore Runtime role + artifact bucket; runtime created by script (class zip pattern, ADR-006) | `modules/agentcore`, `scripts/deploy_agent.sh` |
| Cost guard: monthly budget, alerts at USD 5/10/20 | `modules/budgets` |

Neon Postgres, Upstash Redis, LangSmith and OpenRouter are external accounts; their URLs/keys go into SSM.

## Order of operations (only after you approve deploying)
1. `aws configure` (your account, ap-south-1). Bedrock model access for Claude Haiku in ap-south-1.
2. `terraform -chdir=infra/terraform/bootstrap init && terraform -chdir=infra/terraform/bootstrap apply` (state bucket).
3. Copy `backend.hcl.example` → `backend.hcl`, `terraform.tfvars.example` → `terraform.tfvars`; fill real values locally.
4. `infra/scripts/build_push_gateway.sh --execute` → put the printed `gateway_image_uri` in `terraform.tfvars`.
5. `infra/scripts/plan.sh` → **review the plan**. Nothing is created.
6. `infra/scripts/apply.sh` → type `apply docksaarthi`. Creates resources.
7. `infra/scripts/put_secrets.sh --execute` (from your local `.env`), then load the seed into Neon:
   `DATABASE_URL=… python -m scripts.load_seed`.
8. `infra/scripts/deploy_agent.sh --execute` → set `agentcore_runtime_arn`, re-plan, apply.
9. `infra/scripts/deploy_web.sh --execute`. Create staff users in Cognito (admin-create only; no self sign-up).
10. Turn on schedules (`schedules_enabled = true`) when you want warmers and the sweeper running.

**Rollback:** re-apply the previous image tag (`gateway_image_uri`) or `deploy_agent.sh` with the previous commit.
**Kill switch:** `/api/admin/killswitch` or SSM `/docksaarthi/killswitch = on` (tickets-only mode).
**Teardown after grading:** `infra/scripts/teardown.sh --execute --yes` (bootstrap bucket kept until last).

## Cost (pilot, expected)
Mostly free tier: Lambda, API Gateway, CloudFront, S3, Cognito (low MAU), EventBridge Scheduler, CloudWatch (14-day logs).
Paid but small: AgentCore Runtime (per-second compute while a turn runs), Bedrock Haiku tokens, ECR storage,
SNS SMS (a few rupees per OTP; India needs DLT registration for production). OpenRouter capped at USD 5.
The budget alerts at USD 5/10/20 by email.

## Verification status (sandbox, 28 Nov 2026)
- Written, **not validated**: no `terraform` binary in the sandbox. CI runs `terraform init -backend=false` + `validate`
  (fmt is a warning). Run `terraform -chdir=infra/terraform init -backend=false && terraform validate` locally first.
- Scripts: `bash -n` syntax-checked; dry-runs exercised; nothing executed against AWS.
- **Uncertain, check before apply:** AgentCore Runtime trust principal/conditions and the `bedrock-agentcore-control`
  CLI flags (they changed during 2025-26); Bedrock Haiku availability/inference-profile IDs in ap-south-1;
  Cognito SMS MFA sandbox limits.

## Deploys (continuous deployment from main, decided 28 Nov 19:02)
- **Infrastructure:** Terraform from the engineer's laptop only (`plan`, review, `apply`). CI runs `fmt`/`validate` but never applies.
- **Every push to `main`** (`.github/workflows/release.yml`): runs the full CI as its gate, then
  1. redeploys the agent to AgentCore if its code changed (content hash; otherwise kept);
  2. builds the gateway image `:<short sha>` (web app inside), pushes it to ECR, applies the DB migrations (idempotent),
     rolls the Lambda to it, smoke-tests a cold start.
  `/api/health` reports the version. Deploys never overlap; a newer queued push replaces an older queued one.
- **Version tags** (`.\scripts\release.ps1 v1.0.0`) do the same with a named image tag, for milestones.
- **Feature branches / PRs** (`.github/workflows/ci.yml`): checks only, never touch AWS.
- ECR keeps the newest images only (lifecycle policy), so per-push images don't grow storage cost.
- AWS sign-in for GitHub is OIDC (`modules/github_oidc`): trusted only for this repo's `v*` tags and `main`, may push to the
  gateway ECR repo and update/invoke the gateway Lambda only.
