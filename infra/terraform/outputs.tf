output "spa_url" { value = module.web.spa_url }
output "spa_bucket" { value = module.web.bucket_name }
output "cloudfront_distribution_id" { value = module.web.distribution_id }
output "api_endpoint" { value = module.api.api_endpoint }
output "gateway_function_name" { value = module.api.function_name }
output "ecr_repository_url" { value = module.ecr.repository_url }
output "cognito_user_pool_id" { value = module.cognito.user_pool_id }
output "cognito_spa_client_id" { value = module.cognito.spa_client_id }
output "cognito_domain_url" { value = module.cognito.domain_url }
output "agentcore_runtime_role_arn" { value = module.agentcore.runtime_role_arn }
output "agent_artifact_bucket" { value = module.agentcore.artifact_bucket }
output "alarm_topic_arn" { value = module.observability.alarm_topic_arn }

output "imagebuild_project" { value = module.imagebuild.project_name }
output "imagebuild_source_bucket" { value = module.imagebuild.source_bucket }
