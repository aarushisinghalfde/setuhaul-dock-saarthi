variable "name" {
  description = "Name prefix, e.g. docksaarthi-pilot."
  type        = string
}

variable "log_retention_days" {
  description = "Retention for every log group in this module."
  type        = number
  default     = 14
}

variable "gateway_function_name" {
  description = "Gateway Lambda function name (log group /aws/lambda/<name>)."
  type        = string
}

variable "cognito_trigger_function_names" {
  description = "Cognito trigger key => Lambda function name. Keys must not be 'gateway'."
  type        = map(string)

  validation {
    condition     = !contains(keys(var.cognito_trigger_function_names), "gateway")
    error_message = "The key 'gateway' is reserved."
  }
}

variable "api_id" {
  description = "HTTP API id, for API Gateway metrics."
  type        = string
}

variable "alarm_email" {
  description = "Email subscribed to the alarm topic."
  type        = string
}

variable "metric_namespace" {
  description = "Custom metric namespace for log-derived metrics."
  type        = string
  default     = "DockSaarthi"
}

variable "api_5xx_rate_threshold_pct" {
  description = "5xx rate alarm threshold (percent)."
  type        = number
  default     = 5
}

variable "lambda_error_rate_threshold_pct" {
  description = "Gateway Lambda error rate alarm threshold (percent)."
  type        = number
  default     = 5
}

variable "escalation_spike_threshold" {
  description = "Escalations per 5 minutes that trigger the spike alarm."
  type        = number
  default     = 10
}
