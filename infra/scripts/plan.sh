#!/usr/bin/env bash
# terraform init + plan -> tfplan. Never applies. The CloudFront origin secret comes from .env (not printed).
source "$(dirname "$0")/_common.sh"
need terraform
[[ -f "$TF/backend.hcl" ]] || { echo "copy infra/terraform/backend.hcl.example to backend.hcl first (bootstrap output)"; exit 1; }
[[ -f "$TF/terraform.tfvars" ]] || { echo "copy terraform.tfvars.example to terraform.tfvars and fill it"; exit 1; }
TF_VAR_cloudfront_origin_secret="$(env_get CLOUDFRONT_SECRET)"; export TF_VAR_cloudfront_origin_secret
[[ -n "$TF_VAR_cloudfront_origin_secret" ]] || { echo "set CLOUDFRONT_SECRET in .env"; exit 1; }
"$ROOT/infra/scripts/package_cognito_triggers.sh" --execute
terraform -chdir="$TF" init -backend-config=backend.hcl
terraform -chdir="$TF" validate
terraform -chdir="$TF" plan -out=tfplan
echo; echo "Review the plan above. Nothing was created. To create resources: infra/scripts/apply.sh"
