variable "github_repo_subjects" {
  description = "Repo forms allowed in the OIDC subject (main branch only), e.g. owner@id/repo@id and owner/repo."
  type        = list(string)
}

variable "role_name" {
  type = string
}

variable "repository_arn" {
  description = "ECR repository the workflow may push to."
  type        = string
}

variable "create_oidc_provider" {
  description = "false if the account already has the GitHub OIDC provider (only one per account is allowed)."
  type        = bool
  default     = true
}

variable "lambda_function_arn" {
  description = "Gateway Lambda the workflow may update (deploy) and invoke (smoke test)."
  type        = string
}

# Agent release (scripts/deploy_agentcore.py in release.yml)
variable "region" { type = string }
variable "account_id" { type = string }
variable "agent_bucket" {
  description = "S3 bucket for agent zips (the workflow may write agent/* only)."
  type        = string
}
variable "agent_runtime_role_arn" {
  description = "Execution role the workflow may pass to AgentCore (and only to AgentCore)."
  type        = string
}
variable "agent_arn_parameter" {
  description = "SSM parameter the workflow writes the runtime ARN to, e.g. /docksaarthi/agentcore_runtime_arn."
  type        = string
}
