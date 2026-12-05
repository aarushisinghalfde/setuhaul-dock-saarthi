# Observability: log groups (created BEFORE the Lambdas so retention applies),
# JSON metric filters for audit events, alarms and the alarm SNS topic.
#
# Log contract (the gateway/trigger code must follow it, see README):
#   one JSON object per stdout line, with a top-level "event" field, e.g.
#   {"event":"audit_event","request_id":"...","action":"CONFIRM",...}
# The Lambdas use log_format = "Text" so these lines reach CloudWatch as-is
# (Python's default Lambda logging prefix would break the JSON filters, so
# the code must write JSON lines itself, not through the stock formatter).

terraform {
  required_providers {
    aws = {
      source = "hashicorp/aws"
    }
  }
}

locals {
  lambda_log_groups = merge(
    { gateway = var.gateway_function_name },
    var.cognito_trigger_function_names,
  )

  # log "event" value => CloudWatch metric name
  event_metrics = {
    audit_event   = "AuditEvents"
    slot_taken    = "SlotTaken"
    escalation    = "Escalations"
    login_refused = "LoginRefused"
  }
}

# ---------------------------------------------------------------------------
# Log groups
# ---------------------------------------------------------------------------
resource "aws_cloudwatch_log_group" "lambda" {
  for_each = local.lambda_log_groups

  name              = "/aws/lambda/${each.value}"
  retention_in_days = var.log_retention_days
}

resource "aws_cloudwatch_log_group" "api_access" {
  name              = "/aws/apigateway/${var.name}-http-api"
  retention_in_days = var.log_retention_days
}

# AgentCore runtime log groups are created by the service with a runtime id in
# the name; scripts/deploy_agent.sh sets their retention to 14 days.

# ---------------------------------------------------------------------------
# Metric filters
# ---------------------------------------------------------------------------
resource "aws_cloudwatch_log_metric_filter" "gateway_events" {
  for_each = local.event_metrics

  name           = "${var.name}-gateway-${each.key}"
  log_group_name = aws_cloudwatch_log_group.lambda["gateway"].name
  pattern        = "{ $.event = \"${each.key}\" }"

  metric_transformation {
    name      = each.value
    namespace = var.metric_namespace
    value     = "1"
    unit      = "Count"
  }
}

# Login refusals are emitted by the Cognito trigger Lambdas too (trip gate).
resource "aws_cloudwatch_log_metric_filter" "trigger_login_refused" {
  for_each = var.cognito_trigger_function_names

  name           = "${var.name}-${each.key}-login_refused"
  log_group_name = aws_cloudwatch_log_group.lambda[each.key].name
  pattern        = "{ $.event = \"login_refused\" }"

  metric_transformation {
    name      = local.event_metrics["login_refused"]
    namespace = var.metric_namespace
    value     = "1"
    unit      = "Count"
  }
}

# ---------------------------------------------------------------------------
# Alarm notifications
# ---------------------------------------------------------------------------
resource "aws_sns_topic" "alarms" {
  name = "${var.name}-alarms"
}

resource "aws_sns_topic_subscription" "alarm_email" {
  topic_arn = aws_sns_topic.alarms.arn
  protocol  = "email"
  endpoint  = var.alarm_email
  # The subscription stays "PendingConfirmation" until the email link is clicked.
}

# ---------------------------------------------------------------------------
# Alarms
# ---------------------------------------------------------------------------
resource "aws_cloudwatch_metric_alarm" "api_5xx_rate" {
  alarm_name          = "${var.name}-api-5xx-rate"
  alarm_description   = "HTTP API 5xx responses above ${var.api_5xx_rate_threshold_pct}% (min 10 requests per 5 min)."
  comparison_operator = "GreaterThanThreshold"
  threshold           = var.api_5xx_rate_threshold_pct
  evaluation_periods  = 2
  datapoints_to_alarm = 2
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alarms.arn]
  ok_actions          = [aws_sns_topic.alarms.arn]

  metric_query {
    id          = "rate"
    expression  = "IF(requests >= 10, 100 * errors / requests, 0)"
    label       = "5xx rate (%)"
    return_data = true
  }

  metric_query {
    id = "errors"

    metric {
      namespace   = "AWS/ApiGateway"
      metric_name = "5xx"
      period      = 300
      stat        = "Sum"
      dimensions = {
        ApiId = var.api_id
      }
    }
  }

  metric_query {
    id = "requests"

    metric {
      namespace   = "AWS/ApiGateway"
      metric_name = "Count"
      period      = 300
      stat        = "Sum"
      dimensions = {
        ApiId = var.api_id
      }
    }
  }
}

resource "aws_cloudwatch_metric_alarm" "gateway_error_rate" {
  alarm_name          = "${var.name}-gateway-error-rate"
  alarm_description   = "Gateway Lambda errors above ${var.lambda_error_rate_threshold_pct}% of invocations (includes scheduler jobs)."
  comparison_operator = "GreaterThanThreshold"
  threshold           = var.lambda_error_rate_threshold_pct
  evaluation_periods  = 2
  datapoints_to_alarm = 2
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alarms.arn]
  ok_actions          = [aws_sns_topic.alarms.arn]

  metric_query {
    id          = "rate"
    expression  = "IF(invocations >= 10, 100 * errors / invocations, 0)"
    label       = "Lambda error rate (%)"
    return_data = true
  }

  metric_query {
    id = "errors"

    metric {
      namespace   = "AWS/Lambda"
      metric_name = "Errors"
      period      = 300
      stat        = "Sum"
      dimensions = {
        FunctionName = var.gateway_function_name
      }
    }
  }

  metric_query {
    id = "invocations"

    metric {
      namespace   = "AWS/Lambda"
      metric_name = "Invocations"
      period      = 300
      stat        = "Sum"
      dimensions = {
        FunctionName = var.gateway_function_name
      }
    }
  }
}

resource "aws_cloudwatch_metric_alarm" "escalation_spike" {
  alarm_name          = "${var.name}-escalation-spike"
  alarm_description   = "More than ${var.escalation_spike_threshold} escalation events in 5 minutes."
  namespace           = var.metric_namespace
  metric_name         = local.event_metrics["escalation"]
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  comparison_operator = "GreaterThanThreshold"
  threshold           = var.escalation_spike_threshold
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alarms.arn]
  ok_actions          = [aws_sns_topic.alarms.arn]
}

# ---------------------------------------------------------------------------------------------- dashboard + turn alarm
# Per-turn metrics come from Embedded Metric Format lines (agent/turnlog.py::emit_metrics), namespace DockSaarthi.
data "aws_region" "dash" {}

resource "aws_cloudwatch_dashboard" "ops" {
  dashboard_name = "${var.name}-ops"
  dashboard_body = jsonencode({
    widgets = [
      { type = "metric", x = 0, y = 0, width = 12, height = 6, properties = {
        title = "Turn time p50 / p95 (ms)", region = data.aws_region.dash.name, view = "timeSeries", period = 300,
        metrics = [["DockSaarthi", "TurnMs", "Host", "lambda", { stat = "p50", label = "p50 in-process" }],
          ["...", { stat = "p95", label = "p95 in-process" }],
          ["DockSaarthi", "TurnMs", "Host", "agentcore", { stat = "p50", label = "p50 AgentCore" }],
          ["...", { stat = "p95", label = "p95 AgentCore" }]] } },
      { type = "metric", x = 12, y = 0, width = 12, height = 6, properties = {
        title = "Turns, tier-3 hand-offs, model errors", region = data.aws_region.dash.name, view = "timeSeries", period = 300, stat = "Sum",
        metrics = [["DockSaarthi", "Turns", "Host", "lambda"], ["DockSaarthi", "Turns", "Host", "agentcore"],
          ["DockSaarthi", "Tier3", "Host", "lambda"], ["DockSaarthi", "Tier3", "Host", "agentcore"],
          ["DockSaarthi", "ModelErrors", "Host", "lambda"], ["DockSaarthi", "ModelErrors", "Host", "agentcore"]] } },
      { type = "metric", x = 0, y = 6, width = 12, height = 6, properties = {
        title = "Model cost (USD) and tokens", region = data.aws_region.dash.name, view = "timeSeries", period = 3600, stat = "Sum",
        metrics = [["DockSaarthi", "CostUSD", "Host", "lambda"], ["DockSaarthi", "CostUSD", "Host", "agentcore"],
          ["DockSaarthi", "InputTokens", "Host", "lambda", { yAxis = "right" }], ["DockSaarthi", "OutputTokens", "Host", "lambda", { yAxis = "right" }]] } },
      { type = "metric", x = 12, y = 6, width = 12, height = 6, properties = {
        title = "Gateway Lambda errors and duration", region = data.aws_region.dash.name, view = "timeSeries", period = 300,
        metrics = [["AWS/Lambda", "Errors", "FunctionName", var.gateway_function_name, { stat = "Sum" }],
          ["AWS/Lambda", "Duration", "FunctionName", var.gateway_function_name, { stat = "p95", yAxis = "right" }]] } },
      { type = "metric", x = 0, y = 12, width = 12, height = 6, properties = {
        title = "Agentic tool loop: tool calls and fallbacks to rules", region = data.aws_region.dash.name, view = "timeSeries", period = 300, stat = "Sum",
        metrics = [["DockSaarthi", "ToolCalls", "Host", "lambda"], ["DockSaarthi", "ToolCalls", "Host", "agentcore"],
          ["DockSaarthi", "ToolLoopFallbacks", "Host", "lambda"], ["DockSaarthi", "ToolLoopFallbacks", "Host", "agentcore"]] } }
    ]
  })
}

resource "aws_cloudwatch_metric_alarm" "turn_p95_slow" {
  alarm_name          = "${var.name}-turn-p95-over-10s"
  alarm_description   = "Driver turn p95 above 10 s for 15 minutes (brief target: a usable answer in seconds)."
  namespace           = "DockSaarthi"
  metric_name         = "TurnMs"
  dimensions          = { Host = "lambda" }
  extended_statistic  = "p95"
  period              = 300
  evaluation_periods  = 3
  threshold           = 10000
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alarms.arn]
}

output "dashboard_name" { value = aws_cloudwatch_dashboard.ops.dashboard_name }
