output "parameter_names" {
  description = "key => full parameter name (secure and string)."
  value = merge(
    { for k, p in aws_ssm_parameter.secure : k => p.name },
    { for k, p in aws_ssm_parameter.string : k => p.name },
  )
}

output "parameter_arns" {
  description = "key => parameter ARN (secure and string)."
  value = merge(
    { for k, p in aws_ssm_parameter.secure : k => p.arn },
    { for k, p in aws_ssm_parameter.string : k => p.arn },
  )
}

output "parameter_path_arn" {
  description = "ARN pattern covering every parameter under the prefix (for IAM)."
  value       = "arn:aws:ssm:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:parameter${var.prefix}/*"
}
