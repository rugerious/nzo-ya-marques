# Private area sign-in: Cognito user pool, Google as the only way in,
# and a pre sign-up trigger that lets in invited emails only.
# The allow-list lives in SSM (created by hand), so no email reaches this public repo.

terraform {
  required_providers {
    aws     = { source = "hashicorp/aws", version = ">= 6.0" }
    archive = { source = "hashicorp/archive", version = ">= 2.4" }
  }
}

data "aws_region" "current" {}
data "aws_caller_identity" "current" {}

locals {
  private_url = "${var.site_url}/private/"
}

# ---------- pre sign-up trigger ----------

data "archive_file" "presignup" {
  type        = "zip"
  source_dir  = var.source_dir
  output_path = "${path.module}/.build/presignup.zip"
  excludes    = ["__pycache__"]
}

resource "aws_cloudwatch_log_group" "presignup" {
  name              = "/aws/lambda/${var.name_prefix}-presignup"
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

resource "aws_iam_role" "presignup" {
  name               = "${var.name_prefix}-presignup"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
}

data "aws_iam_policy_document" "presignup" {
  statement {
    sid       = "Logs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.presignup.arn}:*"]
  }
  statement {
    sid       = "AllowList"
    actions   = ["ssm:GetParameter"]
    resources = ["arn:aws:ssm:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:parameter${var.allowlist_param}"]
  }
}

resource "aws_iam_role_policy" "presignup" {
  role   = aws_iam_role.presignup.id
  policy = data.aws_iam_policy_document.presignup.json
}

resource "aws_lambda_function" "presignup" {
  function_name    = "${var.name_prefix}-presignup"
  role             = aws_iam_role.presignup.arn
  runtime          = "python3.13"
  handler          = "presignup.handler"
  filename         = data.archive_file.presignup.output_path
  source_code_hash = data.archive_file.presignup.output_base64sha256
  timeout          = 5
  memory_size      = 128

  environment {
    variables = {
      ALLOWLIST_PARAM = var.allowlist_param
    }
  }

  depends_on = [aws_cloudwatch_log_group.presignup]
}

resource "aws_lambda_permission" "cognito" {
  statement_id  = "AllowCognitoInvoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.presignup.function_name
  principal     = "cognito-idp.amazonaws.com"
  source_arn    = aws_cognito_user_pool.private.arn
}

# ---------- user pool ----------

resource "aws_cognito_user_pool" "private" {
  name                = "${var.name_prefix}-private"
  deletion_protection = "ACTIVE"

  # Google is the only door: the app client offers no password sign-in, and the
  # pre sign-up trigger refuses every sign-up that is not an invited Google account
  # (including direct SignUp API calls with the public client ID).

  lambda_config {
    pre_sign_up = aws_lambda_function.presignup.arn
  }
}

resource "aws_cognito_user_pool_domain" "login" {
  domain       = var.domain_prefix
  user_pool_id = aws_cognito_user_pool.private.id
}

resource "aws_cognito_identity_provider" "google" {
  user_pool_id  = aws_cognito_user_pool.private.id
  provider_name = "Google"
  provider_type = "Google"

  # The last six are filled in by AWS when the provider is created; writing them
  # here keeps every plan clean instead of trying to remove them each time.
  provider_details = {
    client_id                     = var.google_client_id
    client_secret                 = var.google_client_secret
    authorize_scopes              = "openid email profile"
    attributes_url                = "https://people.googleapis.com/v1/people/me?personFields="
    attributes_url_add_attributes = "true"
    authorize_url                 = "https://accounts.google.com/o/oauth2/v2/auth"
    oidc_issuer                   = "https://accounts.google.com"
    token_request_method          = "POST"
    token_url                     = "https://www.googleapis.com/oauth2/v4/token"
  }

  # "name" is not mapped on purpose: Google would overwrite it on every sign-in,
  # and the house calls its owner Rogério (set once on the user, see README).
  attribute_mapping = {
    email    = "email"
    username = "sub"
  }
}

resource "aws_cognito_user_pool_client" "site" {
  name         = "${var.name_prefix}-site"
  user_pool_id = aws_cognito_user_pool.private.id

  # A browser app: no client secret, authorization code with PKCE.
  generate_secret                      = false
  allowed_oauth_flows_user_pool_client = true
  allowed_oauth_flows                  = ["code"]
  allowed_oauth_scopes                 = ["openid", "email", "profile"]
  supported_identity_providers         = [aws_cognito_identity_provider.google.provider_name]
  callback_urls                        = [local.private_url]
  logout_urls                          = [local.private_url]
  prevent_user_existence_errors        = "ENABLED"

  access_token_validity  = 1
  id_token_validity      = 1
  refresh_token_validity = 1
  token_validity_units {
    access_token  = "hours"
    id_token      = "hours"
    refresh_token = "days"
  }
}

resource "aws_cognito_user_group" "owner" {
  name         = "owner"
  user_pool_id = aws_cognito_user_pool.private.id
  description  = "Rogério: everything, including the job radar."
}

resource "aws_cognito_user_group" "family" {
  name         = "family"
  user_pool_id = aws_cognito_user_pool.private.id
  description  = "Family view, no work items."
}
