variable "name" {
  description = "Repository name, e.g. docksaarthi-pilot-gateway."
  type        = string
}

variable "force_delete" {
  description = "Delete the repository even if it contains images (teardown)."
  type        = bool
  default     = true
}

variable "keep_images" {
  description = "How many images to keep."
  type        = number
  default     = 5
}
