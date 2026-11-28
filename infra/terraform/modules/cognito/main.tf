# Cognito for DockSaarthi (ADR-009, 08-auth-rbac.md, LLD §7).
#
# - No self sign-up: accounts are created by admin only (drivers provisioned
#   from `drivers`, staff from `facility_contacts`).
# - Drivers: CUSTOM_AUTH (driver ID + booking code -> SMS OTP, password
#   fallback) via Define/Create/Verify Auth Challenge triggers. The OTP SMS is
#   sent by the CreateAuthChallenge code through SNS.
# - Staff: SRP password + SMS MFA (Cognito sends the MFA SMS through the SNS
#   role below). MFA is "OPTIONAL" at pool level and switched ON per staff
#   user at provisioning (admin-set-user-mfa-preference), because drivers use
#   CUSTOM_AUTH and must not get a second SMS challenge.
# - PreAuthentication: the trip gate (optional toggle).
# - PreTokenGeneration (V2_0 event): role, driver_id, trip_id / facility_ids
#   claims in the ACCESS token. V2_0 needs the Essentials (or Plus) tier.
#
# Trigger code lives in the repo at gateway/cognito_triggers.py; this module
# only references handler names. Cognito waits at most 5 s for a trigger.

terraform {
  required_providers {
    aws = {
      source = "hashicorp/aws"
    }
    archive = {
      source = "hashicorp/archive"
    }
  }
}

data "aws_caller_identity" "current" {}

locals {
  handlers = {
    define_auth_challenge          = "gateway.cognito_triggers.define_auth_challenge"
    create_auth_challenge          = "gateway.cognito_triggers.create_auth_challenge"
    verify_auth_challenge_response = "gateway.cognito_triggers.verify_auth_challenge_response"
    pre_token_generation           = "gateway.cognito_triggers.pre_token_generation"
    pre_authentication             = "gateway.cognito_triggers.pre_authentication"
  }

  # Only build the triggers that the root asked for (pre_authentication is optional).
  triggers = { for k, fn in var.trigger_function_names : k => {
    function_name = fn
    handler       = local.handlers[k]
  } }

  callback_urls = [for u in var.callback_base_urls : "${trimsuffix(u, "/")}/auth/callback"]
  logout_urls   = [for u in var.callback_base_urls : "${trimsuffix(u, "/")}/"]

  sms_external_id = "${var.name}-cognito-sms"
}

# ---------------------------------------------------------------------------
# Trigger Lambdas (zip package)
# ---------------------------------------------------------------------------
data "archive_file" "triggers" {
  type        = "zip"
  source_dir  = var.triggers_source_dir
  output_path = "${path.root}/.build/cognito_triggers.zip"
  # Glob patterns (archive provider >= 2.3). Secrets never belong in the package.
  excludes = [
    "**/.env",
    "**/.env.*",
    "**/__pycache__/**",
    "**/tests/**",
  ]
}

data "aws_iam_policy_document" "lambda_trust" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "triggers" {
  name               = "${var.name}-cognito-triggers"
  assume_role_policy = data.aws_iam_policy_document.lambda_trust.json
}

data "aws_iam_policy_document" "triggers" {
  statement {
    sid       = "WriteOwnLogs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = [for arn in values(var.trigger_log_group_arns) : "${arn}:*"]
  }

  statement {
    sid       = "ReadConfigFromSsm"
    actions   = ["ssm:GetParameter", "ssm:GetParameters"]
    resources = [var.ssm_parameter_path_arn]
  }

  statement {
    sid       = "DecryptSecureStringsViaSsm"
    actions   = ["kms:Decrypt"]
    resources = ["*"]

    condition {
      test     = "StringEquals"
      variable = "kms:ViaService"
      values   = ["ssm.${var.region}.amazonaws.com"]
    }
  }

  # CreateAuthChallenge sends the driver OTP by SMS. Direct-to-phone SNS
  # publish has no resource ARN to scope to, so "*" is required here.
  # (A Deny on topic ARNs was considered but not added: unverified whether it
  # could also match direct SMS publishes.)
  statement {
    sid       = "SendOtpSms"
    actions   = ["sns:Publish"]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "triggers" {
  name   = "cognito-triggers"
  role   = aws_iam_role.triggers.id
  policy = data.aws_iam_policy_document.triggers.json
}

resource "aws_lambda_function" "trigger" {
  for_each = local.triggers

  function_name    = each.value.function_name
  role             = aws_iam_role.triggers.arn
  runtime          = "python3.12"
  handler          = each.value.handler
  filename         = data.archive_file.triggers.output_path
  source_code_hash = data.archive_file.triggers.output_base64sha256
  architectures    = ["x86_64"]
  memory_size      = 512
  # Cognito gives triggers 5 s in total; a Neon cold start eats into this.
  timeout = 5

  environment {
    variables = merge(var.trigger_environment, {
      TRIGGER_NAME = each.key
    })
  }

  logging_config {
    log_format = "Text"
    log_group  = var.trigger_log_group_names[each.key]
  }

  depends_on = [aws_iam_role_policy.triggers]
}

resource "aws_lambda_permission" "cognito" {
  for_each = local.triggers

  statement_id  = "AllowCognitoInvoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.trigger[each.key].function_name
  principal     = "cognito-idp.amazonaws.com"
  source_arn    = aws_cognito_user_pool.this.arn
}

# ---------------------------------------------------------------------------
# SNS role for Cognito-sent SMS (staff MFA)
# ---------------------------------------------------------------------------
data "aws_iam_policy_document" "sms_trust" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["cognito-idp.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "sts:ExternalId"
      values   = [local.sms_external_id]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [data.aws_caller_identity.current.account_id]
    }
  }
}

resource "aws_iam_role" "sms" {
  name               = "${var.name}-cognito-sms"
  assume_role_policy = data.aws_iam_policy_document.sms_trust.json
}

data "aws_iam_policy_document" "sms" {
  statement {
    actions   = ["sns:Publish"]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "sms" {
  name   = "cognito-sms"
  role   = aws_iam_role.sms.id
  policy = data.aws_iam_policy_document.sms.json
}

# ---------------------------------------------------------------------------
# User pool
# ---------------------------------------------------------------------------
resource "aws_cognito_user_pool" "this" {
  name = var.name
  # Essentials is needed for the V2_0 pre-token event (access-token claims).
  # UNVERIFIED: argument name/values for provider 6.x; check the registry docs.
  user_pool_tier      = "ESSENTIALS"
  deletion_protection = var.deletion_protection
  mfa_configuration   = "OPTIONAL"

  admin_create_user_config {
    allow_admin_create_user_only = true
  }

  username_configuration {
    case_sensitive = false
  }

  password_policy {
    minimum_length                   = 12
    require_lowercase                = true
    require_uppercase                = true
    require_numbers                  = true
    require_symbols                  = true
    temporary_password_validity_days = 3
  }

  # No self-service recovery: dispatch/admin resets passwords.
  account_recovery_setting {
    recovery_mechanism {
      name     = "admin_only"
      priority = 1
    }
  }

  sms_authentication_message = "DockSaarthi sign-in code: {####}"

  sms_configuration {
    external_id    = local.sms_external_id
    sns_caller_arn = aws_iam_role.sms.arn
    sns_region     = var.region
  }

  lambda_config {
    define_auth_challenge          = aws_lambda_function.trigger["define_auth_challenge"].arn
    create_auth_challenge          = aws_lambda_function.trigger["create_auth_challenge"].arn
    verify_auth_challenge_response = aws_lambda_function.trigger["verify_auth_challenge_response"].arn
    pre_authentication             = try(aws_lambda_function.trigger["pre_authentication"].arn, null)

    pre_token_generation_config {
      lambda_arn     = aws_lambda_function.trigger["pre_token_generation"].arn
      lambda_version = "V2_0"
    }
  }

  depends_on = [aws_iam_role_policy.sms]
}

resource "aws_cognito_user_group" "roles" {
  for_each = var.groups

  name         = each.key
  user_pool_id = aws_cognito_user_pool.this.id
  description  = each.value.description
  precedence   = each.value.precedence
}

resource "aws_cognito_user_pool_domain" "this" {
  domain       = var.domain_prefix
  user_pool_id = aws_cognito_user_pool.this.id
}

# Public SPA client: no secret, authorization-code flow (PKCE is done by the
# SPA with oidc-client-ts; public clients cannot hold a secret). CUSTOM_AUTH is
# called directly by the driver login screen (InitiateAuth/RespondToAuthChallenge).
resource "aws_cognito_user_pool_client" "spa" {
  name            = "${var.name}-spa"
  user_pool_id    = aws_cognito_user_pool.this.id
  generate_secret = false

  explicit_auth_flows = [
    "ALLOW_CUSTOM_AUTH",
    "ALLOW_USER_SRP_AUTH",
    "ALLOW_REFRESH_TOKEN_AUTH",
  ]

  allowed_oauth_flows_user_pool_client = true
  allowed_oauth_flows                  = ["code"]
  allowed_oauth_scopes                 = ["openid", "profile", "phone"]
  supported_identity_providers         = ["COGNITO"]
  callback_urls                        = local.callback_urls
  logout_urls                          = local.logout_urls

  prevent_user_existence_errors = "ENABLED"
  enable_token_revocation       = true
  # Minutes the CUSTOM_AUTH session stays valid between challenges (OTP + fallback).
  auth_session_validity = 5

  access_token_validity  = var.access_token_validity_minutes
  id_token_validity      = var.access_token_validity_minutes
  refresh_token_validity = var.refresh_token_validity_hours

  token_validity_units {
    access_token  = "minutes"
    id_token      = "minutes"
    refresh_token = "hours"
  }
}
