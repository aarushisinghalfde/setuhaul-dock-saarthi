variable "name" { type = string }
variable "limit_usd" { type = number }
variable "alert_thresholds_usd" { type = list(number) }
variable "email" { type = string }
