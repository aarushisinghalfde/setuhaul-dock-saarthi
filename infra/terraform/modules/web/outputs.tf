output "spa_url" { value = "https://${aws_cloudfront_distribution.cdn.domain_name}" }
output "bucket_name" { value = aws_s3_bucket.spa.bucket }
output "distribution_id" { value = aws_cloudfront_distribution.cdn.id }
