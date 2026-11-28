variable "region" {
  description = "AWS region for the state bucket (same as the main stack)."
  type        = string
  default     = "ap-south-1"
}

variable "project" {
  description = "Project slug used in names and tags."
  type        = string
  default     = "docksaarthi"
}

variable "state_bucket_name" {
  description = "Optional explicit bucket name. Default: <project>-tfstate-<account_id>-<region>."
  type        = string
  default     = null
}
