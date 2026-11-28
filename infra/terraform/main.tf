# DockSaarthi main stack (ap-south-1 or ap-southeast-2; region and account come from tfvars + backend config).
#
# Module wiring and why there is no dependency cycle:
#   cognito (app client callback URLs) <- web (CloudFront domain)
#   web (API origin domain)            <- api (aws_apigatewayv2_api only)
#   api (JWT issuer/audience, env)     <- cognito (pool + client)
# Terraform builds its graph per resource, not per module, so this is fine as
# long as module.api's `api_domain` output depends only on
# aws_apigatewayv2_api (it does) and no module uses `depends_on`.
# If a future edit introduces a real cycle, set the callback URLs through
# var.cognito_extra_callback_urls in a second apply instead.
#
# The AgentCore runtime itself is NOT managed here (ADR-006): it is created by
# scripts/deploy_agent.sh using module.agentcore's role and artifact bucket.

data "aws_caller_identity" "current" {}

locals {
  name       = "${var.project}-${var.environment}"
  account_id = data.aws_caller_identity.current.account_id
  ssm_prefix = "/${var.project}"

  tags = {
    Project     = var.project
    Environment = var.environment
    ManagedBy   = "terraform"
  }

  gateway_function_name = "${local.name}-gateway"

  # Cognito trigger key => Lambda function name. The handler names live in the
  # cognito module (gateway.cognito_triggers.<key>).
  trigger_function_names_all = {
    define_auth_challenge           = "${local.name}-cog-define-auth"
    create_auth_challenge           = "${local.name}-cog-create-auth"
    verify_auth_challenge_response  = "${local.name}-cog-verify-auth"
    pre_token_generation            = "${local.name}-cog-pre-token"
    pre_authentication              = "${local.name}-cog-pre-auth"
  }
  trigger_function_names = {
    for k, v in local.trigger_function_names_all : k => v
    if k != "pre_authentication" || var.enable_pre_authentication_trigger
  }

  cognito_domain_url = "https://${var.cognito_domain_prefix}.auth.${var.region}.amazoncognito.com"

  # Bedrock Claude Haiku ARNs shared by the gateway and the agent runtime roles.
  bedrock_profiles = var.bedrock_inference_profile_ids != null ? var.bedrock_inference_profile_ids : (
    var.region == "ap-southeast-2"
    ? ["au.anthropic.claude-haiku-4-5-20251001-v1:0", "global.anthropic.claude-haiku-4-5-20251001-v1:0", "apac.amazon.nova-micro-v1:0"]
    : ["in.anthropic.claude-haiku-4-5-20251001-v1:0", "global.anthropic.claude-haiku-4-5-20251001-v1:0", "apac.amazon.nova-micro-v1:0"]
  )
  bedrock_model_arns = concat(
    [for m in var.bedrock_foundation_model_ids : "arn:aws:bedrock:${var.region}::foundation-model/${m}"],
    [for p in local.bedrock_profiles : "arn:aws:bedrock:${var.region}:${local.account_id}:inference-profile/${p}"],
    # Cross-region inference profiles route to the foundation model in other
    # regions, so the model ARN must be allowed with a region wildcard.
    [for m in concat(var.bedrock_foundation_model_ids, ["amazon.nova-micro-v1:0"]) : "arn:aws:bedrock:*::foundation-model/${m}"],
  )

  # SecureString parameters (placeholder values; real values via scripts/put_secrets.sh).
  secure_parameters = {
    database_url             = "Neon Postgres connection URL (pooled)"
    redis_url                = "Upstash Redis TCP URL (rediss://...)"
    openrouter_api_key       = "OpenRouter API key (capped at USD 5)"
    langsmith_api_key        = "LangSmith API key"
    cloudfront_origin_secret = "Secret header value CloudFront sends to API Gateway"
    geoapify_api_key         = "Geoapify routing API key (truck route ETA from a shared location)"
  }

  # Non-secret runtime config, String parameters.
  string_parameters = {
    killswitch = {
      value       = "off"
      description = "Kill switch: 'on' = tickets-only mode. Flipped by /api/admin/killswitch or the CLI."
    }
  }

  ssm_names = module.ssm.parameter_names

  # Environment shared by the gateway Lambda and the Cognito trigger Lambdas.
  # Secrets are NEVER here: only SSM parameter names, resolved at cold start.
  common_env = {
    APP_ENV                      = "aws"
    AUTH_MODE                    = "cognito"
    COGNITO_REGION               = var.region
    SSM_PREFIX                   = local.ssm_prefix
    DATABASE_URL_SSM_PARAM       = local.ssm_names["database_url"]
    REDIS_URL_SSM_PARAM          = local.ssm_names["redis_url"]
    KILLSWITCH_SSM_PARAM         = local.ssm_names["killswitch"]
    SCENARIO_CLOCK               = var.scenario_clock
    SCENARIO_NOW                 = var.scenario_now
    LOG_FORMAT                   = "json"
  }

  gateway_env = merge(local.common_env, {
    COGNITO_USER_POOL_ID            = module.cognito.user_pool_id
    COGNITO_APP_CLIENT_ID           = module.cognito.spa_client_id
    AGENT_MODE                      = var.agent_mode
    AGENTCORE_RUNTIME_ARN           = var.agentcore_runtime_arn
    AGENTCORE_RUNTIME_ARN_SSM_PARAM = "${local.ssm_prefix}/agentcore_runtime_arn" # written by the release
    AGENTCORE_ASSUME_ROLE_ARN       = var.agentcore_assume_role_arn
    AGENTCORE_REGION                = var.agentcore_region
    LLM_PRIMARY                     = var.llm_primary
    LLM_SECONDARY                   = var.llm_secondary
    LLM_FAKE                        = "0"
    PRESIDIO_ENABLED                = "1"
    LANGSMITH_TRACING               = "true"
    LANGSMITH_PROJECT               = var.langsmith_project
    OPENROUTER_API_KEY_SSM_PARAM    = local.ssm_names["openrouter_api_key"]
    LANGSMITH_API_KEY_SSM_PARAM     = local.ssm_names["langsmith_api_key"]
    CLOUDFRONT_SECRET_SSM_PARAM     = local.ssm_names["cloudfront_origin_secret"]
    GEOAPIFY_API_KEY_SSM_PARAM      = local.ssm_names["geoapify_api_key"]
    # Only enforced behind CloudFront; without it API Gateway is the public entry (JWT + throttling still apply).
    ORIGIN_SECRET_HEADER            = var.cloudfront_enabled ? var.origin_secret_header_name : ""
    COGNITO_DOMAIN_URL              = local.cognito_domain_url
    METRIC_NAMESPACE                = "DockSaarthi"
  })
}

module "ssm" {
  source = "./modules/ssm"

  prefix            = local.ssm_prefix
  secure_parameters = local.secure_parameters
  string_parameters = local.string_parameters
}

module "observability" {
  source = "./modules/observability"

  name                           = local.name
  log_retention_days             = var.log_retention_days
  gateway_function_name          = local.gateway_function_name
  cognito_trigger_function_names = local.trigger_function_names
  api_id                         = module.api.api_id
  alarm_email                    = var.alarm_email
  api_5xx_rate_threshold_pct     = var.api_5xx_rate_threshold_pct
  lambda_error_rate_threshold_pct = var.lambda_error_rate_threshold_pct
  escalation_spike_threshold     = var.escalation_spike_threshold
}

module "ecr" {
  source = "./modules/ecr"

  name         = "${local.name}-gateway"
  force_delete = var.ecr_force_delete
}

# Newest gateway image pushed by the Release workflow (.github/workflows/release.yml, on a v* tag), unless pinned.
data "aws_ecr_image" "gateway_latest" {
  count           = var.gateway_image_uri == "" ? 1 : 0
  repository_name = module.ecr.repository_name
  most_recent     = true
}

locals {
  # Public URL of the app: CloudFront when enabled, otherwise API Gateway serves the web app and the API (PayNest).
  public_url = var.cloudfront_enabled ? module.web[0].spa_url : module.api.api_endpoint

  gateway_image_uri = var.gateway_image_uri != "" ? var.gateway_image_uri : "${module.ecr.repository_url}@${data.aws_ecr_image.gateway_latest[0].image_digest}"
}

# GitHub Actions (Release workflow, on a v* tag) builds the gateway image, pushes it to ECR and rolls the Lambda.
module "github_oidc" {
  source = "./modules/github_oidc"

  github_repo_subjects = [var.github_repo_immutable, var.github_repo]
  role_name            = "${local.name}-github-ecr-push"
  repository_arn       = module.ecr.repository_arn
  create_oidc_provider = var.create_github_oidc_provider
  lambda_function_arn  = "arn:aws:lambda:${var.region}:${local.account_id}:function:${local.gateway_function_name}"

  # agent release (scripts/deploy_agentcore.py)
  region                 = var.region
  account_id             = local.account_id
  agent_bucket           = module.agentcore.artifact_bucket
  agent_runtime_role_arn = module.agentcore.runtime_role_arn
  agent_arn_parameter    = "${local.ssm_prefix}/agentcore_runtime_arn"
}

module "cognito" {
  source = "./modules/cognito"

  name                           = local.name
  region                         = var.region
  domain_prefix                  = var.cognito_domain_prefix
  deletion_protection            = var.cognito_deletion_protection
  callback_base_urls             = concat([local.public_url], var.cognito_extra_callback_urls)
  access_token_validity_minutes  = var.access_token_validity_minutes
  refresh_token_validity_hours   = var.refresh_token_validity_hours
  triggers_source_dir            = coalesce(var.cognito_triggers_source_dir, "${path.root}/../.build/cognito_triggers")
  trigger_function_names         = local.trigger_function_names
  trigger_log_group_names        = module.observability.cognito_trigger_log_group_names
  trigger_log_group_arns         = module.observability.cognito_trigger_log_group_arns
  trigger_environment            = local.common_env
  ssm_parameter_path_arn         = module.ssm.parameter_path_arn
}

module "web" {
  source = "./modules/web"
  count  = var.cloudfront_enabled ? 1 : 0

  name                      = local.name
  account_id                = local.account_id
  region                    = var.region
  api_origin_domain         = module.api.api_domain
  origin_secret_header_name = var.origin_secret_header_name
  origin_secret             = var.cloudfront_origin_secret
  cognito_domain_url        = local.cognito_domain_url
  price_class               = var.cloudfront_price_class
  force_destroy             = var.force_destroy_buckets
}

module "api" {
  source = "./modules/api"

  name                  = local.name
  region                = var.region
  account_id            = local.account_id
  function_name         = local.gateway_function_name
  image_uri             = local.gateway_image_uri
  image_command         = var.gateway_image_command
  architecture          = var.gateway_architecture
  memory_mb             = var.gateway_memory_mb
  timeout_s             = var.gateway_timeout_s
  environment_variables = local.gateway_env
  log_group_name        = module.observability.gateway_log_group_name
  log_group_arn         = module.observability.gateway_log_group_arn
  access_log_group_arn  = module.observability.api_access_log_group_arn
  jwt_issuer            = module.cognito.issuer_url
  jwt_audience          = [module.cognito.spa_client_id]
  ssm_parameter_path_arn = module.ssm.parameter_path_arn
  killswitch_parameter_arn = module.ssm.parameter_arns["killswitch"]
  agentcore_runtime_arn     = var.agentcore_runtime_arn
  agentcore_assume_role_arn = var.agentcore_assume_role_arn
  bedrock_model_arns    = local.bedrock_model_arns
  throttle_rate_limit   = var.api_throttle_rate_limit
  throttle_burst_limit  = var.api_throttle_burst_limit
}

module "scheduler" {
  source = "./modules/scheduler"

  name       = local.name
  lambda_arn = module.api.function_arn
  enabled    = var.schedules_enabled
}

module "agentcore" {
  source = "./modules/agentcore"

  name                   = local.name
  region                 = var.region
  account_id             = local.account_id
  api_execution_arn      = module.api.execution_arn
  ssm_parameter_path_arn = module.ssm.parameter_path_arn
  bedrock_model_arns     = local.bedrock_model_arns
  force_destroy          = var.force_destroy_buckets
}

module "budgets" {
  source = "./modules/budgets"

  name                  = local.name
  limit_usd             = var.budget_limit_usd
  alert_thresholds_usd  = var.budget_alert_thresholds_usd
  email                 = var.budget_email
}
