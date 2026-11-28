variable "name" { type = string }
variable "account_id" { type = string }
variable "region" { type = string }
variable "api_origin_domain" { type = string }
variable "origin_secret_header_name" { type = string }
variable "origin_secret" {
  type      = string
  sensitive = true
}
variable "cognito_domain_url" { type = string }
variable "price_class" { type = string }
variable "force_destroy" { type = bool }
