# Private API: HTTP API with a Cognito JWT authorizer in front of a small Lambda.
# CloudFront sends nzoyamarques.com/api/* here, so the site and the API share one origin.

terraform {
  required_providers {
    aws     = { source = "hashicorp/aws", version = ">= 6.0" }
    archive = { source = "hashicorp/archive", version = ">= 2.4" }
  }
}

# ---------- code ----------

data "archive_file" "api" {
  type        = "zip"
  source_dir  = var.source_dir
  output_path = "${path.module}/.build/api.zip"
  excludes    = ["__pycache__"]
}

resource "aws_cloudwatch_log_group" "me" {
  name              = "/aws/lambda/${var.name_prefix}-api-me"
  retention_in_days = 14
}

data "aws_iam_policy_document" "lambda_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "me" {
  name               = "${var.name_prefix}-api-me"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
}

data "aws_iam_policy_document" "me" {
  statement {
    sid       = "Logs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.me.arn}:*"]
  }
}

resource "aws_iam_role_policy" "me" {
  role   = aws_iam_role.me.id
  policy = data.aws_iam_policy_document.me.json
}

resource "aws_lambda_function" "me" {
  function_name    = "${var.name_prefix}-api-me"
  role             = aws_iam_role.me.arn
  runtime          = "python3.13"
  handler          = "me.handler"
  filename         = data.archive_file.api.output_path
  source_code_hash = data.archive_file.api.output_base64sha256
  timeout          = 5
  memory_size      = 128

  depends_on = [aws_cloudwatch_log_group.me]
}

# ---------- HTTP API ----------

resource "aws_apigatewayv2_api" "private" {
  name          = "${var.name_prefix}-private"
  protocol_type = "HTTP"
}

resource "aws_apigatewayv2_authorizer" "cognito" {
  api_id           = aws_apigatewayv2_api.private.id
  name             = "cognito"
  authorizer_type  = "JWT"
  identity_sources = ["$request.header.Authorization"]

  jwt_configuration {
    issuer   = var.issuer
    audience = [var.audience]
  }
}

resource "aws_apigatewayv2_integration" "me" {
  api_id                 = aws_apigatewayv2_api.private.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.me.invoke_arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "me" {
  api_id             = aws_apigatewayv2_api.private.id
  route_key          = "GET /api/me"
  target             = "integrations/${aws_apigatewayv2_integration.me.id}"
  authorization_type = "JWT"
  authorizer_id      = aws_apigatewayv2_authorizer.cognito.id
}

resource "aws_apigatewayv2_stage" "default" {
  api_id      = aws_apigatewayv2_api.private.id
  name        = "$default"
  auto_deploy = true

  # A private page for a handful of people: a low ceiling keeps any abuse cheap.
  default_route_settings {
    throttling_burst_limit = 10
    throttling_rate_limit  = 5
  }
}

resource "aws_lambda_permission" "api" {
  statement_id  = "AllowApiGatewayInvoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.me.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.private.execution_arn}/*/*/api/me"
}

# ---------- job radar (owner only; the group check lives in the code) ----------

data "aws_region" "current" {}
data "aws_caller_identity" "current" {}

resource "aws_cloudwatch_log_group" "jobs" {
  name              = "/aws/lambda/${var.name_prefix}-api-jobs"
  retention_in_days = 14
}

resource "aws_iam_role" "jobs" {
  name               = "${var.name_prefix}-api-jobs"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
}

data "aws_iam_policy_document" "jobs" {
  statement {
    sid       = "Logs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.jobs.arn}:*"]
  }
  statement {
    sid       = "ReadJobsAndMarkApplied"
    actions   = ["dynamodb:Scan", "dynamodb:UpdateItem"]
    resources = [var.jobs_table_arn]
  }
  statement {
    sid       = "SkillsForRelevance"
    actions   = ["ssm:GetParameter"]
    resources = ["arn:aws:ssm:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:parameter${var.searches_param}"]
  }
}

resource "aws_iam_role_policy" "jobs" {
  role   = aws_iam_role.jobs.id
  policy = data.aws_iam_policy_document.jobs.json
}

resource "aws_lambda_function" "jobs" {
  function_name    = "${var.name_prefix}-api-jobs"
  role             = aws_iam_role.jobs.arn
  runtime          = "python3.13"
  handler          = "jobs.handler"
  filename         = data.archive_file.api.output_path
  source_code_hash = data.archive_file.api.output_base64sha256
  timeout          = 28   # API Gateway gives up at 30 s
  memory_size      = 1024 # Lambda CPU grows with memory: the list reads ~900 ads each time

  environment {
    variables = {
      TABLE_NAME     = var.jobs_table_name
      SEARCHES_PARAM = var.searches_param
    }
  }

  depends_on = [aws_cloudwatch_log_group.jobs]
}

resource "aws_apigatewayv2_integration" "jobs" {
  api_id                 = aws_apigatewayv2_api.private.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.jobs.invoke_arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "jobs" {
  for_each = toset(["GET /api/jobs", "POST /api/jobs/{source}/{job_id}/applied", "POST /api/mute"])

  api_id             = aws_apigatewayv2_api.private.id
  route_key          = each.value
  target             = "integrations/${aws_apigatewayv2_integration.jobs.id}"
  authorization_type = "JWT"
  authorizer_id      = aws_apigatewayv2_authorizer.cognito.id
}

resource "aws_lambda_permission" "api_jobs" {
  statement_id  = "AllowApiGatewayInvoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.jobs.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.private.execution_arn}/*/*/api/*"
}
