# Gateway: FastAPI in a Lambda container image (Mangum) behind an HTTP API with a Cognito JWT authorizer.
# /internal/* uses AWS_IAM (scheduler/agent). NOTHING HAS BEEN APPLIED.

resource "aws_iam_role" "lambda" {
  name = "${var.function_name}-role"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "lambda.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

data "aws_iam_policy_document" "lambda" {
  statement {
    sid       = "Logs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${var.log_group_arn}:*"]
  }
  statement {
    sid       = "ReadOwnParameters"
    actions   = ["ssm:GetParameter", "ssm:GetParameters", "ssm:GetParametersByPath"]
    resources = [var.ssm_parameter_path_arn, "${var.ssm_parameter_path_arn}/*"]
  }
  statement {
    # uploaded test runs continue in the background: the gateway invokes itself asynchronously (only itself)
    sid       = "ContinueTestRuns"
    actions   = ["lambda:InvokeFunction"]
    resources = ["arn:aws:lambda:${var.region}:${var.account_id}:function:${var.function_name}"]
  }
  statement {
    sid       = "FlipKillSwitch"
    actions   = ["ssm:PutParameter"]
    resources = [var.killswitch_parameter_arn]
  }
  statement {
    sid       = "DecryptSecureStrings"
    actions   = ["kms:Decrypt"]
    resources = ["*"]
    condition {
      test     = "StringEquals"
      variable = "kms:ViaService"
      values   = ["ssm.${var.region}.amazonaws.com"]
    }
  }
  statement {
    sid       = "BedrockModels"
    actions   = ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"]
    resources = var.bedrock_model_arns
  }
  statement {
    # Sign-in codes by SMS (driver without a booking code; staff MFA when STAFF_MFA=sms). Direct SMS publishing has no
    # topic ARN, so the resource is "*"; the deny below blocks publishing to topics/endpoints.
    sid       = "SignInSms"
    actions   = ["sns:Publish"]
    resources = ["*"]
  }
  statement {
    sid       = "NoTopicPublish"
    effect    = "Deny"
    actions   = ["sns:Publish"]
    resources = ["arn:aws:sns:*:*:*"]
  }
  statement {
    sid       = "Metrics"
    actions   = ["cloudwatch:PutMetricData"]
    resources = ["*"]
    condition {
      test     = "StringEquals"
      variable = "cloudwatch:namespace"
      values   = ["DockSaarthi"]
    }
  }
  statement {
    # The release (scripts/deploy_agentcore.py) creates runtime docksaarthi_agent-<id> and writes its ARN to SSM;
    # only that runtime can be invoked. A pinned ARN in tfvars narrows it further.
    sid     = "InvokeAgent"
    actions = ["bedrock-agentcore:InvokeAgentRuntime"]
    resources = var.agentcore_runtime_arn != "" ? [var.agentcore_runtime_arn, "${var.agentcore_runtime_arn}/*"] : [
      "arn:aws:bedrock-agentcore:${var.region}:${var.account_id}:runtime/docksaarthi_agent-*",
      "arn:aws:bedrock-agentcore:${var.region}:${var.account_id}:runtime/docksaarthi_agent-*/*",
    ]
  }
}

resource "aws_iam_role_policy" "lambda" {
  name   = "least-privilege"
  role   = aws_iam_role.lambda.id
  policy = data.aws_iam_policy_document.lambda.json
}

resource "aws_lambda_function" "gateway" {
  function_name = var.function_name
  role          = aws_iam_role.lambda.arn
  package_type  = "Image"
  image_uri     = var.image_uri
  architectures = [var.architecture]
  memory_size   = var.memory_mb
  timeout       = var.timeout_s

  image_config {
    command = var.image_command
  }

  environment {
    variables = var.environment_variables
  }

  logging_config {
    log_format = "Text" # the app already writes one JSON object per line
    log_group  = var.log_group_name
  }
}

resource "aws_apigatewayv2_api" "http" {
  name          = "${var.name}-api"
  protocol_type = "HTTP"
}

resource "aws_apigatewayv2_integration" "lambda" {
  api_id                 = aws_apigatewayv2_api.http.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.gateway.invoke_arn
  payload_format_version = "2.0"
  timeout_milliseconds   = 29000
}

resource "aws_apigatewayv2_authorizer" "jwt" {
  api_id           = aws_apigatewayv2_api.http.id
  name             = "cognito"
  authorizer_type  = "JWT"
  identity_sources = ["$request.header.Authorization"]
  jwt_configuration {
    issuer   = var.jwt_issuer
    audience = var.jwt_audience
  }
}

locals {
  # route key => authorization: NONE (public), JWT (Cognito) or AWS_IAM (scheduler / agent tools)
  routes = {
    "GET /"                    = "NONE" # web app (served by the gateway while CloudFront is off)
    "GET /{proxy+}"            = "NONE" # web app assets and client-side routes; /api and /internal are more specific
    "GET /api/health"          = "NONE"
    "POST /api/auth/{proxy+}"  = "NONE"
    "ANY /api/{proxy+}"        = "JWT"
    "POST /internal/{proxy+}"  = "AWS_IAM"
    "GET /internal/{proxy+}"   = "AWS_IAM"
  }
}

resource "aws_apigatewayv2_route" "r" {
  for_each           = local.routes
  api_id             = aws_apigatewayv2_api.http.id
  route_key          = each.key
  target             = "integrations/${aws_apigatewayv2_integration.lambda.id}"
  authorization_type = each.value
  authorizer_id      = each.value == "JWT" ? aws_apigatewayv2_authorizer.jwt.id : null
}

resource "aws_apigatewayv2_stage" "default" {
  api_id      = aws_apigatewayv2_api.http.id
  name        = "$default"
  auto_deploy = true

  default_route_settings {
    throttling_rate_limit  = var.throttle_rate_limit
    throttling_burst_limit = var.throttle_burst_limit
  }

  access_log_settings {
    destination_arn = var.access_log_group_arn
    format = jsonencode({
      requestId = "$context.requestId", ip = "$context.identity.sourceIp", routeKey = "$context.routeKey",
      status = "$context.status", latency = "$context.responseLatency", error = "$context.authorizer.error"
    })
  }
}

resource "aws_lambda_permission" "apigw" {
  statement_id  = "AllowHttpApi"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.gateway.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.http.execution_arn}/*/*"
}
