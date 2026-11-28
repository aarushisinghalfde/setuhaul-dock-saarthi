# SSM parameters for DockSaarthi.
#
# SecureStrings are created with a PLACEHOLDER value; the real values are put
# by scripts/put_secrets.sh from the local .env (never committed). Terraform
# ignores later value changes.
#
# CAVEAT (R5 §5): on refresh the AWS provider reads parameters back WITH
# decryption, so after put_secrets.sh runs the real values can appear in the
# Terraform state. The state bucket is private, TLS-only and encrypted; limit
# who can read it. Alternative: switch to the write-only `value_wo` +
# `value_wo_version` arguments (Terraform >= 1.11) and drop ignore_changes.

terraform {
  required_providers {
    aws = {
      source = "hashicorp/aws"
    }
  }
}

data "aws_caller_identity" "current" {}
data "aws_region" "current" {}

resource "aws_ssm_parameter" "secure" {
  for_each = var.secure_parameters

  name        = "${var.prefix}/${each.key}"
  description = each.value
  type        = "SecureString"
  tier        = "Standard"
  # Dummy placeholder; scripts/put_secrets.sh refuses to leave this in place.
  value = "PLACEHOLDER-set-by-put_secrets.sh"

  lifecycle {
    ignore_changes = [value]
  }
}

resource "aws_ssm_parameter" "string" {
  for_each = var.string_parameters

  name        = "${var.prefix}/${each.key}"
  description = each.value.description
  type        = "String"
  tier        = "Standard"
  value       = each.value.value

  # The kill switch is flipped at runtime (gateway admin route / CLI).
  lifecycle {
    ignore_changes = [value]
  }
}
