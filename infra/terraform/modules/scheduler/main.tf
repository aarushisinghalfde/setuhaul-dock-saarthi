# EventBridge Scheduler -> gateway Lambda: warmers every 5 min (cold starts, ADR-009), hold sweeper and the
# contention tick every minute. Payloads are handled by gateway.lambda_handler without HTTP.
resource "aws_iam_role" "scheduler" {
  name = "${var.name}-scheduler"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "scheduler.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

resource "aws_iam_role_policy" "invoke" {
  role = aws_iam_role.scheduler.id
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = "lambda:InvokeFunction", Resource = var.lambda_arn }]
  })
}

locals {
  jobs = {
    warm  = { rate = "rate(5 minutes)", input = { job = "warm" } }
    sweep = { rate = "rate(1 minute)", input = { job = "sweep" } }
    tick  = { rate = "rate(1 minute)", input = { job = "tick" } }
    judge = { rate = "rate(15 minutes)", input = { job = "judge" } } # online evals: LLM judge on sampled live turns
  }
}

resource "aws_scheduler_schedule" "job" {
  for_each            = local.jobs
  name                = "${var.name}-${each.key}"
  schedule_expression = each.value.rate
  state               = var.enabled ? "ENABLED" : "DISABLED"

  flexible_time_window { mode = "OFF" }

  target {
    arn      = var.lambda_arn
    role_arn = aws_iam_role.scheduler.arn
    input    = jsonencode(each.value.input)
    retry_policy {
      maximum_retry_attempts       = 0
      maximum_event_age_in_seconds = 60
    }
  }
}
