# ---------------------------------------------------------------------------
# General
# ---------------------------------------------------------------------------
variable "region" {
  description = "AWS region: ap-south-1 (Mumbai) or ap-southeast-2 (Sydney, the verified account's project region)."
  type        = string
  default     = "ap-south-1"

  validation {
    condition     = contains(["ap-south-1", "ap-southeast-2"], var.region)
    error_message = "DockSaarthi runs in ap-south-1 or ap-southeast-2 (AgentCore + Bedrock available in both)."
  }
}

variable "project" {
  description = "Project slug used in names, tags and the SSM prefix (/<project>/...)."
  type        = string
  default     = "docksaarthi"
}

variable "environment" {
  description = "Environment name used in resource names."
  type        = string
  default     = "pilot"
}

variable "alarm_email" {
  description = "Email subscribed to the CloudWatch alarm SNS topic (confirm the subscription email after apply)."
  type        = string
}

variable "budget_email" {
  description = "Email that receives AWS Budgets alerts."
  type        = string
}

# ---------------------------------------------------------------------------
# Budgets
# ---------------------------------------------------------------------------
variable "budget_limit_usd" {
  description = "Monthly budget limit in USD."
  type        = number
  default     = 20
}

variable "budget_alert_thresholds_usd" {
  description = "Absolute USD thresholds (actual spend) that trigger budget emails."
  type        = list(number)
  default     = [5, 10, 20]
}

# ---------------------------------------------------------------------------
# Gateway (API Lambda, container image)
# ---------------------------------------------------------------------------
variable "gateway_image_uri" {
  description = "Optional pin for the gateway image (ECR URI with tag or digest). Empty = use the newest image in the repo, which CI pushes on every green main build."
  type        = string
  default     = ""

  validation {
    condition     = var.gateway_image_uri == "" || can(regex("^[0-9]{12}\\.dkr\\.ecr\\.ap-south-1\\.amazonaws\\.com/.+[:@].+$", var.gateway_image_uri))
    error_message = "gateway_image_uri must be empty or an ECR image URI with a tag or digest."
  }
}

variable "gateway_image_command" {
  description = "Lambda image CMD override: the Mangum handler. gateway/lambda_handler.py does not exist yet in the repo (see README 'code contract')."
  type        = list(string)
  default     = ["gateway.lambda_handler.handler"]
}

variable "gateway_architecture" {
  description = "Lambda architecture. Must match the image platform built by build_push_gateway.sh."
  type        = string
  default     = "x86_64"

  validation {
    condition     = contains(["x86_64", "arm64"], var.gateway_architecture)
    error_message = "gateway_architecture must be x86_64 or arm64."
  }
}

variable "gateway_memory_mb" {
  description = "Gateway Lambda memory (Presidio + spaCy sm + models need headroom)."
  type        = number
  default     = 2048
}

variable "gateway_timeout_s" {
  description = "Gateway Lambda timeout. API Gateway HTTP API caps integrations at 30 s; the agent turn cap is 25 s."
  type        = number
  default     = 29

  validation {
    condition     = var.gateway_timeout_s >= 1 && var.gateway_timeout_s <= 29
    error_message = "gateway_timeout_s must be between 1 and 29 seconds."
  }
}

variable "agent_mode" {
  description = "AGENT_MODE for the gateway: 'agentcore' (use the runtime whose ARN the release wrote to SSM; in-process if none or on error) or 'inprocess' (kill switch, ADR-006)."
  type        = string
  default     = "agentcore"

  validation {
    condition     = contains(["agentcore", "inprocess"], var.agent_mode)
    error_message = "agent_mode must be agentcore or inprocess."
  }
}

variable "agentcore_runtime_arn" {
  description = "Optional pin. Normally empty: the release creates docksaarthi_agent and writes its ARN to SSM, and the gateway may invoke only docksaarthi_agent-*."
  type        = string
  default     = ""

  validation {
    condition     = var.agentcore_runtime_arn == "" || can(regex("^arn:aws:bedrock-agentcore:[a-z0-9-]+:[0-9]{12}:runtime/[A-Za-z0-9_-]+$", var.agentcore_runtime_arn))
    error_message = "agentcore_runtime_arn must be empty or arn:aws:bedrock-agentcore:<region>:<acct>:runtime/<id> (without the /runtime-endpoint/... suffix)."
  }
}

variable "bedrock_foundation_model_ids" {
  description = "Bedrock foundation model IDs (Claude Haiku) the gateway and agent may invoke. UNVERIFIED default: confirm with `aws bedrock list-foundation-models --region ap-south-1 --by-provider anthropic`."
  type        = list(string)
  default     = ["anthropic.claude-haiku-4-5-20251001-v1:0"]
}

variable "bedrock_inference_profile_ids" {
  description = "Optional override of the cross-region inference profile IDs (e.g. an apac.* Haiku profile) if the chosen Haiku is not served in-region. When set, foundation-model ARNs are also allowed in all regions (needed for cross-region routing; note under DPDP)."
  type        = list(string)
  # in.* keeps inference in India (default route); global.* is allowed so the llm_order flag can select it after
  # the model comparison, without an infra change. It routes outside India: select it only knowingly (DPDP note).
  # null = by region: Mumbai in.* (India) + global.*; Sydney au.* (Australia) + global.*
  default = null
}

variable "llm_primary" {
  description = "LLM_PRIMARY passed to gateway and agent (init_chat_model string)."
  type        = string
  default     = "openrouter:google/gemini-2.5-flash"
}

variable "llm_secondary" {
  description = "LLM_SECONDARY passed to gateway and agent (init_chat_model string)."
  type        = string
  default     = "bedrock:in.anthropic.claude-haiku-4-5-20251001-v1:0"
}

variable "langsmith_project" {
  description = "LangSmith project name (not secret)."
  type        = string
  default     = "docksaarthi"
}

variable "scenario_clock" {
  description = "SCENARIO_CLOCK for the gateway: 'pinned' (demo) or 'real'."
  type        = string
  default     = "pinned"
}

variable "scenario_now" {
  description = "SCENARIO_NOW when the clock is pinned (O8: 4 Aug 2026 10:15 IST)."
  type        = string
  default     = "2026-08-04T10:15:00+05:30"
}

variable "api_throttle_rate_limit" {
  description = "HTTP API stage steady-state requests/second (also limits direct execute-api abuse)."
  type        = number
  default     = 20
}

variable "api_throttle_burst_limit" {
  description = "HTTP API stage burst limit."
  type        = number
  default     = 40
}

# ---------------------------------------------------------------------------
# Web (S3 + CloudFront)
# ---------------------------------------------------------------------------
variable "cloudfront_origin_secret" {
  description = "Secret header value CloudFront adds to /api/* requests; the gateway compares it with SSM /<project>/cloudfront_origin_secret. Pass via TF_VAR_cloudfront_origin_secret (scripts/plan.sh reads it from .env without printing). Never put it in tfvars. It is stored in the (encrypted) state."
  type        = string
  sensitive   = true

  validation {
    condition     = length(var.cloudfront_origin_secret) >= 32
    error_message = "cloudfront_origin_secret must be at least 32 characters (e.g. `openssl rand -hex 32`)."
  }
}

variable "origin_secret_header_name" {
  description = "Name of the CloudFront -> API Gateway secret header."
  type        = string
  default     = "X-Origin-Verify"
}

variable "cloudfront_price_class" {
  description = "CloudFront price class. PriceClass_200 includes India edge locations."
  type        = string
  default     = "PriceClass_200"
}

variable "force_destroy_buckets" {
  description = "Allow terraform destroy to delete non-empty web/artifact buckets (pilot teardown)."
  type        = bool
  default     = true
}

# ---------------------------------------------------------------------------
# Cognito
# ---------------------------------------------------------------------------
variable "cognito_domain_prefix" {
  description = "Cognito hosted domain prefix (must be globally unique in the region)."
  type        = string
}

variable "cognito_extra_callback_urls" {
  description = "Extra OAuth callback/logout URLs (e.g. http://localhost:5173/auth/callback for local SPA against cloud Cognito). Keep empty in the demo."
  type        = list(string)
  default     = []
}

variable "cognito_deletion_protection" {
  description = "ACTIVE or INACTIVE. INACTIVE lets teardown delete the pool after grading (O15)."
  type        = string
  default     = "INACTIVE"
}

variable "cognito_triggers_source_dir" {
  description = "Directory zipped for the Cognito trigger Lambdas (built by scripts/build_cognito_triggers.sh). Null = <infra>/.build/cognito_triggers."
  type        = string
  default     = null
}

variable "enable_pre_authentication_trigger" {
  description = "Wire the PreAuthentication trip-gate trigger (08-auth-rbac §2). Requires gateway.cognito_triggers.pre_authentication to exist."
  type        = bool
  default     = true
}

variable "access_token_validity_minutes" {
  description = "Access/ID token lifetime (08-auth-rbac: 60 min; R5 suggested 15)."
  type        = number
  default     = 60
}

variable "refresh_token_validity_hours" {
  description = "Refresh token lifetime (08-auth-rbac: 12 h)."
  type        = number
  default     = 12
}

# ---------------------------------------------------------------------------
# Observability / scheduler
# ---------------------------------------------------------------------------
variable "log_retention_days" {
  description = "CloudWatch log retention (O13: logs 14 days)."
  type        = number
  default     = 14
}

variable "api_5xx_rate_threshold_pct" {
  description = "Alarm when API 5xx rate exceeds this percentage (LLD §9: 5%)."
  type        = number
  default     = 5
}

variable "lambda_error_rate_threshold_pct" {
  description = "Alarm when gateway Lambda error rate exceeds this percentage."
  type        = number
  default     = 5
}

variable "escalation_spike_threshold" {
  description = "Alarm when more than this many escalation events occur in 5 minutes."
  type        = number
  default     = 10
}

variable "schedules_enabled" {
  description = "Enable EventBridge schedules. 1-minute jobs keep the Neon compute awake: disable outside demo windows to save free-tier hours."
  type        = bool
  default     = true
}

variable "ecr_force_delete" {
  description = "Allow terraform destroy to delete the ECR repository with images in it."
  type        = bool
  default     = true
}

variable "github_repo" {
  description = "GitHub owner/repo whose main branch may push the gateway image (OIDC)."
  type        = string
  default     = "aarushisinghalfde/setuhaul-dock-saarthi"
}

variable "github_repo_immutable" {
  description = "Same repo with GitHub's immutable IDs, as it appears in the OIDC subject (seen in CloudTrail)."
  type        = string
  default     = "aarushisinghalfde@319837126/setuhaul-dock-saarthi@1474265098"
}

variable "create_github_oidc_provider" {
  description = "Set false if this AWS account already has the token.actions.githubusercontent.com OIDC provider."
  type        = bool
  default     = true
}

variable "cloudfront_enabled" {
  description = "CloudFront in front of S3 (web) and API Gateway. Off until AWS verifies the account for CloudFront (support case 179586070200338); meanwhile API Gateway serves the web app and the API (same approach as PayNest)."
  type        = bool
  default     = false
}

variable "agentcore_assume_role_arn" {
  description = "Optional: role in ANOTHER AWS account that hosts the AgentCore runtime (and Bedrock). The gateway assumes it to invoke the runtime. Empty = runtime in this account."
  type        = string
  default     = ""
}

variable "agentcore_region" {
  description = "Region of the AgentCore runtime when it is hosted elsewhere (empty = this region)."
  type        = string
  default     = ""
}
