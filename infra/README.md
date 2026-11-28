# DockSaarthi infrastructure (AWS, Terraform)

The live pilot runs in **ap-southeast-2 (Sydney)**. Any region with Lambda, API Gateway and Cognito works.

## Modules
| Module | Creates |
|---|---|
| `terraform/bootstrap/` | S3 state bucket (versioned, encrypted, native lock file). Apply once |
| `modules/ecr` | Gateway image repository + lifecycle policy |
| `modules/api` | Gateway Lambda (container), API Gateway HTTP API + routes, IAM, log group |
| `modules/cognito` | User pool, groups (driver / coordinator / shift_manager / admin), SPA client, CUSTOM_AUTH trigger Lambdas |
| `modules/ssm` | SecureString parameters (placeholders; real values via `scripts/put_secrets.*`, never printed) |
| `modules/scheduler` | EventBridge Scheduler: warmers, 1-min hold sweeper and contention tick |
| `modules/observability` | Metric filters, error-rate alarm, SNS alarm topic |
| `modules/budgets` | Monthly budget with alerts |
| `modules/github_oidc` | GitHub Actions OIDC role (ECR push, Lambda update, migrations): no AWS keys in GitHub |
| `modules/agentcore` | AgentCore runtime role + artifact bucket (runtime deployed by `scripts/deploy_agentcore.py`) |
| `modules/web` | Optional private S3 + CloudFront for the SPA (off; the gateway serves the SPA) |

## Deploy to your own AWS account
Prerequisites: AWS CLI v2, Terraform ≥ 1.6, Docker, a Postgres database (e.g. Supabase), an OpenRouter key.
```bash
# 1. State bucket (once)
terraform -chdir=infra/terraform/bootstrap init && terraform -chdir=infra/terraform/bootstrap apply
# 2. Config: copy the examples and fill in your account, region and bucket
cp infra/terraform/backend.hcl.example infra/terraform/backend.hcl
cp infra/terraform/terraform.tfvars.example infra/terraform/terraform.tfvars
# 3. Database: schema + seed
DATABASE_URL=<postgres url> python -m scripts.load_seed && DATABASE_URL=<postgres url> python -m scripts.migrate
# 4. Registry + CI role first, so GitHub can push the image
cd infra/terraform && terraform init -backend-config=backend.hcl
terraform apply -target=module.ecr -target=module.github_oidc
#    In GitHub, set the repo Variables AWS_ACCOUNT_ID and AWS_REGION, then push to main (CI builds the image)
# 5. Everything else, then the secrets (Terraform first, then put_secrets)
terraform plan -out=tfplan && terraform apply tfplan
../scripts/put_secrets.sh --execute            # Windows: ..\scripts\put_secrets.ps1 -EnvFile ..\..\.env -Region <region>
# 6. Demo users
python -m scripts.provision_cognito --pool <cognito_user_pool_id> --region <region>
```
Open the `spa_url` output, under `/driver` and `/console`.

**Teardown:** run `terraform destroy`, then empty and delete the state bucket.
