variable "github_repo" {
  description = "owner/repo allowed to assume the role (main branch only)."
  type        = string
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
