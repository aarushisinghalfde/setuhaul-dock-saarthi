variable "name" { type = string }
variable "region" { type = string }
variable "account_id" { type = string }
variable "function_name" { type = string }
variable "image_uri" { type = string }
variable "image_command" { type = list(string) }
variable "architecture" { type = string }
variable "memory_mb" { type = number }
variable "timeout_s" { type = number }
variable "environment_variables" { type = map(string) }
variable "log_group_name" { type = string }
variable "log_group_arn" { type = string }
variable "access_log_group_arn" { type = string }
variable "jwt_issuer" { type = string }
variable "jwt_audience" { type = list(string) }
variable "ssm_parameter_path_arn" { type = string }
variable "killswitch_parameter_arn" { type = string }
variable "agentcore_runtime_arn" { type = string }
variable "bedrock_model_arns" { type = list(string) }
variable "throttle_rate_limit" { type = number }
variable "throttle_burst_limit" { type = number }
variable "agentcore_assume_role_arn" {
  type    = string
  default = ""
}
