variable "name" {
  description = "Name prefix, e.g. docksaarthi-pilot."
  type        = string
}

variable "region" {
  description = "AWS region (SNS SMS region and KMS ViaService condition)."
  type        = string
}

variable "domain_prefix" {
  description = "Cognito hosted domain prefix (globally unique per region)."
  type        = string
}

variable "deletion_protection" {
  description = "ACTIVE or INACTIVE."
  type        = string
  default     = "INACTIVE"

  validation {
    condition     = contains(["ACTIVE", "INACTIVE"], var.deletion_protection)
    error_message = "deletion_protection must be ACTIVE or INACTIVE."
  }
}

variable "callback_base_urls" {
  description = "Base URLs of the SPA (https://<cloudfront-domain>, ...). /auth/callback is appended."
  type        = list(string)
}

variable "access_token_validity_minutes" {
  description = "Access and ID token lifetime in minutes."
  type        = number
  default     = 60
}

variable "refresh_token_validity_hours" {
  description = "Refresh token lifetime in hours."
  type        = number
  default     = 12
}

variable "groups" {
  description = "Cognito groups = DockSaarthi roles (08-auth-rbac §1). Lower precedence wins."
  type = map(object({
    description = string
    precedence  = number
  }))
  default = {
    admin = {
      description = "Ops lead: config, users, everything"
      precedence  = 1
    }
    shift_manager = {
      description = "All facilities, after-21:00 approvals, bumps, kill switch"
      precedence  = 2
    }
    coordinator = {
      description = "Own facility: console, approvals, tickets, assisted booking"
      precedence  = 3
    }
    driver = {
      description = "Driver with an active trip: own trip only"
      precedence  = 4
    }
  }
}

variable "triggers_source_dir" {
  description = "Directory zipped into the trigger package (must contain gateway/cognito_triggers.py and its dependencies)."
  type        = string
}

variable "trigger_function_names" {
  description = "Trigger key => Lambda function name. Must include define_auth_challenge, create_auth_challenge, verify_auth_challenge_response and pre_token_generation; pre_authentication is optional."
  type        = map(string)

  validation {
    condition = alltrue([
      for k in ["define_auth_challenge", "create_auth_challenge", "verify_auth_challenge_response", "pre_token_generation"] :
      contains(keys(var.trigger_function_names), k)
    ])
    error_message = "The four required triggers must be present."
  }
}

variable "trigger_log_group_names" {
  description = "Trigger key => pre-created log group name."
  type        = map(string)
}

variable "trigger_log_group_arns" {
  description = "Trigger key => pre-created log group ARN."
  type        = map(string)
}

variable "trigger_environment" {
  description = "Environment variables for the trigger Lambdas (SSM parameter NAMES only, never values)."
  type        = map(string)
}

variable "ssm_parameter_path_arn" {
  description = "ARN pattern for /<project>/* parameters."
  type        = string
}
