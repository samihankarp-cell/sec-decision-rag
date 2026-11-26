terraform {
  required_version = ">= 1.5"
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 6.0" }
  }
}

variable "region" {
  type    = string
  default = "us-east-2"
}

variable "profile" {
  type    = string
  default = "redstone"
}

# The site's origins: local dev and the Vercel production address.
variable "allowed_origins" {
  type    = list(string)
  default = ["http://localhost:3000", "https://sec-decision-rag.vercel.app"]
}

# Full image URI incl. tag, written by infra/build_and_push.ps1 into image.auto.tfvars.
variable "image_uri" {
  type = string
}

variable "monthly_budget_usd" {
  type    = string
  default = "10"
}

provider "aws" {
  region  = var.region
  profile = var.profile
}

data "aws_caller_identity" "me" {}

locals {
  name       = "secrag"
  account_id = data.aws_caller_identity.me.account_id
  # created by infra/put-secrets.ps1, never by Terraform (state would hold the values)
  secret_params = [
    "/secrag/gemini-api-key",
    "/secrag/nvidia-api-key-1",
    "/secrag/nvidia-api-key-2",
    "/secrag/database-url",
  ]
  secret_arns = [for p in local.secret_params : "arn:aws:ssm:${var.region}:${local.account_id}:parameter${p}"]
}

# --- image registry ------------------------------------------------------------------------------------
resource "aws_ecr_repository" "agent" {
  name                 = "${local.name}-agent"
  image_tag_mutability = "MUTABLE"

  image_scanning_configuration {
    scan_on_push = true
  }
}

resource "aws_ecr_lifecycle_policy" "agent" {
  repository = aws_ecr_repository.agent.name
  policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "keep the 5 newest images"
      selection    = { tagStatus = "any", countType = "imageCountMoreThan", countNumber = 5 }
      action       = { type = "expire" }
    }]
  })
}

# --- jobs + daily counter ----------------------------------------------------------------------------------
resource "aws_dynamodb_table" "jobs" {
  name         = "${local.name}-jobs"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "pk"

  attribute {
    name = "pk"
    type = "S"
  }

  ttl {
    attribute_name = "ttl"
    enabled        = true
  }

  server_side_encryption {
    enabled = true
  }
}

# --- logs ----------------------------------------------------------------------------------------------------
resource "aws_cloudwatch_log_group" "agent" {
  name              = "/aws/lambda/${local.name}-agent"
  retention_in_days = 14
}

resource "aws_cloudwatch_log_group" "api" {
  name              = "/aws/lambda/${local.name}-api"
  retention_in_days = 14
}

# --- IAM (least privilege) ---------------------------------------------------------------------------------
data "aws_iam_policy_document" "assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "agent" {
  name               = "${local.name}-agent"
  assume_role_policy = data.aws_iam_policy_document.assume.json
}

resource "aws_iam_role" "api" {
  name               = "${local.name}-api"
  assume_role_policy = data.aws_iam_policy_document.assume.json
}

data "aws_iam_policy_document" "agent" {
  statement {
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.agent.arn}:*"]
  }
  statement {
    actions   = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem"]
    resources = [aws_dynamodb_table.jobs.arn]
  }
  statement {
    actions   = ["ssm:GetParameter"]
    resources = local.secret_arns
  }
  statement {
    actions   = ["kms:Decrypt"]
    resources = ["*"]
    condition {
      test     = "StringEquals"
      variable = "kms:ViaService"
      values   = ["ssm.${var.region}.amazonaws.com"]
    }
  }
}

data "aws_iam_policy_document" "api" {
  statement {
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.api.arn}:*"]
  }
  statement {
    actions   = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem"]
    resources = [aws_dynamodb_table.jobs.arn]
  }
  statement {
    actions   = ["lambda:InvokeFunction"]
    resources = [aws_lambda_function.agent.arn]
  }
}

resource "aws_iam_role_policy" "agent" {
  role   = aws_iam_role.agent.id
  policy = data.aws_iam_policy_document.agent.json
}

resource "aws_iam_role_policy" "api" {
  role   = aws_iam_role.api.id
  policy = data.aws_iam_policy_document.api.json
}

# --- Lambda: the worker (runs the agent, 25-100 s per question) -------------------------------------------------
resource "aws_lambda_function" "agent" {
  function_name                  = "${local.name}-agent"
  role                           = aws_iam_role.agent.arn
  package_type                   = "Image"
  image_uri                      = var.image_uri
  architectures                  = ["x86_64"]
  memory_size                    = 3008
  timeout                        = 300
  reserved_concurrent_executions = 2

  image_config {
    command = ["secrag.service.agent_handler.handler"]
  }

  environment {
    variables = {
      JOBS_TABLE        = aws_dynamodb_table.jobs.name
      SECRAG_PARSED_DIR = "parsed_nemo"
    }
  }

  depends_on = [aws_cloudwatch_log_group.agent, aws_iam_role_policy.agent]
}

# Async invoke: never retry (a retry would run, and pay for, the same question twice).
resource "aws_lambda_function_event_invoke_config" "agent" {
  function_name                = aws_lambda_function.agent.function_name
  maximum_retry_attempts       = 0
  maximum_event_age_in_seconds = 900
}

# --- Lambda: the thin API (validate, count, queue, report) ---------------------------------------------------
resource "aws_lambda_function" "api" {
  function_name = "${local.name}-api"
  role          = aws_iam_role.api.arn
  package_type  = "Image"
  image_uri     = var.image_uri
  architectures = ["x86_64"]
  memory_size   = 512
  timeout       = 10

  image_config {
    command = ["secrag.service.api_handler.handler"]
  }

  environment {
    variables = {
      JOBS_TABLE     = aws_dynamodb_table.jobs.name
      AGENT_FUNCTION = aws_lambda_function.agent.function_name
    }
  }

  depends_on = [aws_cloudwatch_log_group.api, aws_iam_role_policy.api]
}

# --- public HTTP API, throttled ----------------------------------------------------------------------------------
resource "aws_apigatewayv2_api" "api" {
  name          = "${local.name}-api"
  protocol_type = "HTTP"

  cors_configuration {
    allow_origins = var.allowed_origins
    allow_methods = ["GET", "POST", "OPTIONS"]
    allow_headers = ["content-type"]
    max_age       = 3600
  }
}

resource "aws_apigatewayv2_integration" "api" {
  api_id                 = aws_apigatewayv2_api.api.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.api.invoke_arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "ask" {
  api_id    = aws_apigatewayv2_api.api.id
  route_key = "POST /ask"
  target    = "integrations/${aws_apigatewayv2_integration.api.id}"
}

resource "aws_apigatewayv2_route" "job" {
  api_id    = aws_apigatewayv2_api.api.id
  route_key = "GET /jobs/{id}"
  target    = "integrations/${aws_apigatewayv2_integration.api.id}"
}

resource "aws_apigatewayv2_stage" "default" {
  api_id      = aws_apigatewayv2_api.api.id
  name        = "$default"
  auto_deploy = true

  default_route_settings {
    throttling_burst_limit = 5
    throttling_rate_limit  = 2
  }
}

resource "aws_lambda_permission" "api" {
  statement_id  = "AllowHttpApi"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.api.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.api.execution_arn}/*/*"
}

# --- watching ----------------------------------------------------------------------------------------------------
resource "aws_cloudwatch_metric_alarm" "agent_errors" {
  alarm_name          = "${local.name}-agent-errors"
  namespace           = "AWS/Lambda"
  metric_name         = "Errors"
  dimensions          = { FunctionName = aws_lambda_function.agent.function_name }
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
  # no actions on purpose
}

# Covers the whole account's spend (no cost filter). No email subscriber: add one in the console.
resource "aws_budgets_budget" "monthly" {
  name         = "${local.name}-monthly"
  budget_type  = "COST"
  limit_amount = var.monthly_budget_usd
  limit_unit   = "USD"
  time_unit    = "MONTHLY"
}

output "api_base_url" {
  value = aws_apigatewayv2_api.api.api_endpoint
}

output "account_id" {
  value = local.account_id
}

output "ecr_repository_url" {
  value = aws_ecr_repository.agent.repository_url
}
