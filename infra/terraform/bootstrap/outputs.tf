output "state_bucket_name" {
  description = "Put this in terraform/backend.hcl as `bucket`."
  value       = aws_s3_bucket.state.bucket
}

output "backend_hcl" {
  description = "Suggested contents for terraform/backend.hcl."
  value       = <<-EOT
    bucket = "${aws_s3_bucket.state.bucket}"
    key    = "${var.project}/pilot/terraform.tfstate"
  EOT
}
