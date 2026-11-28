output "spa_url" { value = local.public_url }
output "spa_bucket" { value = var.cloudfront_enabled ? module.web[0].bucket_name : null }
output "cloudfront_distribution_id" { value = var.cloudfront_enabled ? module.web[0].distribution_id : null }
output "api_endpoint" { value = module.api.api_endpoint }
output "gateway_function_name" { value = module.api.function_name }
output "ecr_repository_url" { value = module.ecr.repository_url }
output "cognito_user_pool_id" { value = module.cognito.user_pool_id }
output "cognito_spa_client_id" { value = module.cognito.spa_client_id }
output "cognito_domain_url" { value = module.cognito.domain_url }
output "agentcore_runtime_role_arn" { value = module.agentcore.runtime_role_arn }
output "agent_artifact_bucket" { value = module.agentcore.artifact_bucket }
output "alarm_topic_arn" { value = module.observability.alarm_topic_arn }

output "github_ecr_push_role_arn" { value = module.github_oidc.role_arn }
