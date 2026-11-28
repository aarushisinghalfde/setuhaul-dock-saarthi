output "project_name" { value = aws_codebuild_project.gateway.name }
output "source_bucket" { value = aws_s3_bucket.src.bucket }
