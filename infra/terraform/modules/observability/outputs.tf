output "gateway_log_group_name" {
  value = aws_cloudwatch_log_group.lambda["gateway"].name
}

output "gateway_log_group_arn" {
  value = aws_cloudwatch_log_group.lambda["gateway"].arn
}

output "cognito_trigger_log_group_names" {
  description = "Trigger key => log group name."
  value       = { for k in keys(var.cognito_trigger_function_names) : k => aws_cloudwatch_log_group.lambda[k].name }
}

output "cognito_trigger_log_group_arns" {
  description = "Trigger key => log group ARN."
  value       = { for k in keys(var.cognito_trigger_function_names) : k => aws_cloudwatch_log_group.lambda[k].arn }
}

output "api_access_log_group_arn" {
  value = aws_cloudwatch_log_group.api_access.arn
}

output "alarm_topic_arn" {
  value = aws_sns_topic.alarms.arn
}

output "metric_namespace" {
  value = var.metric_namespace
}
