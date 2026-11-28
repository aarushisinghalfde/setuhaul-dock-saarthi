# Lets GitHub Actions (this repo's main branch only) push the gateway image to ECR with short-lived OIDC
# credentials: no AWS keys stored in GitHub.

terraform {
  required_providers {
    aws = {
      source = "hashicorp/aws"
    }
  }
}

resource "aws_iam_openid_connect_provider" "github" {
  count          = var.create_oidc_provider ? 1 : 0
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

data "aws_iam_openid_connect_provider" "github" {
  count = var.create_oidc_provider ? 0 : 1
  url   = "https://token.actions.githubusercontent.com"
}

locals {
  provider_arn = var.create_oidc_provider ? aws_iam_openid_connect_provider.github[0].arn : data.aws_iam_openid_connect_provider.github[0].arn
}

data "aws_iam_policy_document" "trust" {
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [local.provider_arn]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }
    condition {
      test     = "StringLike"
      variable = "token.actions.githubusercontent.com:sub"
      # Releases run from version tags (v*) or a manual run on main. GitHub's subject now carries immutable IDs
      # (owner@id/repo@id); the plain form is kept for older tokens.
      values = flatten([for r in var.github_repo_subjects : ["repo:${r}:ref:refs/tags/v*", "repo:${r}:ref:refs/heads/main"]])
    }
  }
}

resource "aws_iam_role" "push" {
  name                 = var.role_name
  assume_role_policy   = data.aws_iam_policy_document.trust.json
  max_session_duration = 3600
}

data "aws_iam_policy_document" "push" {
  statement {
    sid       = "EcrAuth"
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"]
  }
  statement {
    sid = "EcrPushThisRepoOnly"
    actions = [
      "ecr:BatchCheckLayerAvailability", "ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer",
      "ecr:InitiateLayerUpload", "ecr:UploadLayerPart", "ecr:CompleteLayerUpload", "ecr:PutImage",
      "ecr:DescribeImages",
    ]
    resources = [var.repository_arn]
  }
  statement {
    sid = "DeployGatewayLambdaOnly"
    actions = [
      "lambda:GetFunction", "lambda:GetFunctionConfiguration", "lambda:UpdateFunctionCode", "lambda:InvokeFunction",
    ]
    resources = [var.lambda_function_arn]
  }

  # ---- agent release: upload the zip, create/update runtime docksaarthi_agent, publish its ARN, smoke-invoke
  statement {
    sid       = "AgentZipUpload"
    actions   = ["s3:PutObject", "s3:GetObject", "s3:AbortMultipartUpload"]
    resources = ["arn:aws:s3:::${var.agent_bucket}/agent/*"]
  }
  statement {
    sid       = "AgentRuntimeList"
    actions   = ["bedrock-agentcore:ListAgentRuntimes"]
    resources = ["*"]
  }
  statement {
    # First runtime in an account: AgentCore creates its service-linked role on the caller's behalf.
    # Allowed only for AgentCore service principals, and only that role path.
    sid       = "AgentCoreServiceLinkedRole"
    actions   = ["iam:CreateServiceLinkedRole"]
    resources = ["arn:aws:iam::${var.account_id}:role/aws-service-role/*bedrock-agentcore*"]
    condition {
      test     = "StringLike"
      variable = "iam:AWSServiceName"
      values   = ["*bedrock-agentcore.amazonaws.com"]
    }
  }
  statement {
    # Create is authorised against runtime/* because the runtime ID (name + random suffix) does not exist yet.
    # The name itself is fixed by scripts/deploy_agentcore.py; update/get/invoke stay scoped to that name below.
    sid       = "AgentRuntimeCreate"
    actions   = ["bedrock-agentcore:CreateAgentRuntime", "bedrock-agentcore:CreateAgentRuntimeEndpoint"]
    resources = ["arn:aws:bedrock-agentcore:${var.region}:${var.account_id}:runtime/*"]
  }
  statement {
    sid = "AgentRuntimeDeployThisAgentOnly"
    actions = [
      "bedrock-agentcore:CreateAgentRuntime", "bedrock-agentcore:UpdateAgentRuntime",
      "bedrock-agentcore:GetAgentRuntime", "bedrock-agentcore:InvokeAgentRuntime",
    ]
    resources = [
      "arn:aws:bedrock-agentcore:${var.region}:${var.account_id}:runtime/docksaarthi_agent-*",
      "arn:aws:bedrock-agentcore:${var.region}:${var.account_id}:runtime/docksaarthi_agent-*/*",
    ]
  }
  statement {
    # creating a runtime also creates its workload identity
    sid       = "AgentWorkloadIdentity"
    actions   = ["bedrock-agentcore:CreateWorkloadIdentity", "bedrock-agentcore:GetWorkloadIdentity", "bedrock-agentcore:UpdateWorkloadIdentity"]
    resources = ["arn:aws:bedrock-agentcore:${var.region}:${var.account_id}:workload-identity-directory/*"]
  }
  statement {
    sid       = "PassAgentRoleToAgentCoreOnly"
    actions   = ["iam:PassRole"]
    resources = [var.agent_runtime_role_arn]
    condition {
      test     = "StringEquals"
      variable = "iam:PassedToService"
      values   = ["bedrock-agentcore.amazonaws.com"]
    }
  }
  statement {
    # the deploy runs idempotent DB migrations before rolling the Lambda
    sid       = "ReadDatabaseUrlForMigrations"
    actions   = ["ssm:GetParameter"]
    resources = ["arn:aws:ssm:${var.region}:${var.account_id}:parameter/docksaarthi/database_url"]
  }
  statement {
    sid       = "PublishAgentArn"
    actions   = ["ssm:PutParameter", "ssm:GetParameter"]
    resources = ["arn:aws:ssm:${var.region}:${var.account_id}:parameter${var.agent_arn_parameter}"]
  }
}

resource "aws_iam_role_policy" "push" {
  name   = "ecr-push"
  role   = aws_iam_role.push.id
  policy = data.aws_iam_policy_document.push.json
}
