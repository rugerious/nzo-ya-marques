# Task 6: fit scoring. Every hour, up to 120 new relevant jobs get a 1-5 fit
# score from a small Bedrock model, read against the private profile in SSM.
# Same code bundle as the radar (handler fit.handler), its own role and schedule.

resource "aws_cloudwatch_log_group" "fit" {
  name              = "/aws/lambda/${local.name}-fit"
  retention_in_days = 14
}

resource "aws_iam_role" "fit" {
  name               = "${local.name}-fit"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
}

data "aws_iam_policy_document" "fit" {
  statement {
    sid       = "Logs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.fit.arn}:*"]
  }
  statement {
    sid       = "ReadJobsWriteScores"
    actions   = ["dynamodb:Scan", "dynamodb:UpdateItem"]
    resources = [aws_dynamodb_table.jobs.arn]
  }
  statement {
    sid       = "ProfileAndSkills"
    actions   = ["ssm:GetParameter"]
    resources = ["${local.param_arn}${var.profile_param}", "${local.param_arn}${var.searches_param}"]
  }
  statement {
    sid       = "AskTheModel"
    actions   = ["bedrock:InvokeModel"]
    resources = ["arn:aws:bedrock:${data.aws_region.current.region}::foundation-model/${var.fit_model_id}"]
  }
}

resource "aws_iam_role_policy" "fit" {
  role   = aws_iam_role.fit.id
  policy = data.aws_iam_policy_document.fit.json
}

resource "aws_lambda_function" "fit" {
  function_name    = "${local.name}-fit"
  role             = aws_iam_role.fit.arn
  runtime          = "python3.13"
  handler          = "fit.handler"
  filename         = data.archive_file.lambda.output_path
  source_code_hash = data.archive_file.lambda.output_base64sha256
  timeout          = 900
  memory_size      = 512

  environment {
    variables = {
      TABLE_NAME     = aws_dynamodb_table.jobs.name
      PROFILE_PARAM  = var.profile_param
      SEARCHES_PARAM = var.searches_param
      FIT_MODEL_ID   = var.fit_model_id
    }
  }

  depends_on = [aws_cloudwatch_log_group.fit]
}

resource "aws_iam_role_policy" "scheduler_fit" {
  name = "invoke-fit"
  role = aws_iam_role.scheduler.id
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = "lambda:InvokeFunction", Resource = aws_lambda_function.fit.arn }]
  })
}

resource "aws_scheduler_schedule" "fit_hourly" {
  name                = "${local.name}-fit-hourly"
  schedule_expression = "rate(1 hour)"
  flexible_time_window {
    mode = "OFF"
  }
  target {
    arn      = aws_lambda_function.fit.arn
    role_arn = aws_iam_role.scheduler.arn
    retry_policy {
      maximum_retry_attempts = 0
    }
  }
}
