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
