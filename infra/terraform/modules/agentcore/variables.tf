variable "name" { type = string }
variable "region" { type = string }
variable "account_id" { type = string }
variable "api_execution_arn" { type = string }
variable "ssm_parameter_path_arn" { type = string }
variable "bedrock_model_arns" { type = list(string) }
variable "force_destroy" { type = bool }
