variable "name" {
  description = "Name prefix for the CodeBuild project, role, log group and source bucket."
  type        = string
}

variable "repository_url" {
  description = "ECR repository URL to push to."
  type        = string
}

variable "repository_arn" {
  description = "ECR repository ARN (scopes the push permission)."
  type        = string
}
