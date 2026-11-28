output "runtime_role_arn" { value = aws_iam_role.runtime.arn }
output "artifact_bucket" { value = aws_s3_bucket.artifacts.bucket }
