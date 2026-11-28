variable "prefix" {
  description = "Parameter path prefix, e.g. /docksaarthi (no trailing slash)."
  type        = string

  validation {
    condition     = can(regex("^/[a-z0-9_-]+$", var.prefix))
    error_message = "prefix must look like /docksaarthi."
  }
}

variable "secure_parameters" {
  description = "SecureString parameters: key => description. Values are placeholders."
  type        = map(string)
}

variable "string_parameters" {
  description = "Plain String parameters: key => { value, description }."
  type = map(object({
    value       = string
    description = string
  }))
  default = {}
}
