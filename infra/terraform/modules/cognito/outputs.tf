output "user_pool_id" {
  value = aws_cognito_user_pool.this.id
}

output "user_pool_arn" {
  value = aws_cognito_user_pool.this.arn
}

output "issuer_url" {
  description = "JWT issuer for the API Gateway authorizer."
  value       = "https://${aws_cognito_user_pool.this.endpoint}"
}

output "spa_client_id" {
  value = aws_cognito_user_pool_client.spa.id
}

output "domain_url" {
  value = "https://${aws_cognito_user_pool_domain.this.domain}.auth.${var.region}.amazoncognito.com"
}

output "group_names" {
  value = [for g in aws_cognito_user_group.roles : g.name]
}

output "trigger_function_names" {
  value = { for k, f in aws_lambda_function.trigger : k => f.function_name }
}
