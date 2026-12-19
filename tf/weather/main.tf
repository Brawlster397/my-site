# Weather pipeline: EventBridge Scheduler -> Lambda -> DynamoDB + S3 latest.json
#
# Designed to stay inside AWS's always-free tiers:
#   - DynamoDB in PROVISIONED mode at 1 RCU / 1 WCU (free tier covers 25 of each;
#     on-demand requests are NOT covered by the free tier). No auto-scaling.
#   - Lambda on arm64 at 128 MB, ~720 runs/month (free tier: 1M requests).
#   - No VPC, so no NAT Gateway charges.
#   - Log retention capped so CloudWatch storage doesn't grow forever.
#
# Terraform owns the infrastructure; GitHub Actions owns the Lambda code after
# the first apply (see lifecycle.ignore_changes on the function).

terraform {
  required_version = ">= 1.5"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 5.0"
    }
    archive = {
      source  = "hashicorp/archive"
      version = ">= 2.4"
    }
  }
}

provider "aws" {
  region = var.region
}

locals {
  function_name = "weather-ingest"
  lambda_src    = "${path.module}/../../lambda/weather_ingest"
}

# ---------------------------------------------------------------- DynamoDB

resource "aws_dynamodb_table" "weather" {
  name           = "weather-history"
  billing_mode   = "PROVISIONED"
  read_capacity  = 1
  write_capacity = 1

  hash_key  = "location" # e.g. "tucson"
  range_key = "ts"       # ISO-8601 UTC, e.g. "2026-12-12T00:15Z"

  attribute {
    name = "location"
    type = "S"
  }
  attribute {
    name = "ts"
    type = "S"
  }

  # Free, and stops a stray `terraform destroy` from wiping your history.
  deletion_protection_enabled = true
}

# ------------------------------------------------------------------ Lambda

data "archive_file" "weather_ingest" {
  type        = "zip"
  source_file = "${local.lambda_src}/handler.py"
  output_path = "${path.module}/build/weather_ingest.zip"
}

resource "aws_cloudwatch_log_group" "weather_ingest" {
  name              = "/aws/lambda/${local.function_name}"
  retention_in_days = 14
}

resource "aws_iam_role" "weather_lambda" {
  name = "${local.function_name}-role"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

# Least privilege: write and query one table, write one S3 prefix, and its own logs.
resource "aws_iam_role_policy" "weather_lambda" {
  name = "${local.function_name}-policy"
  role = aws_iam_role.weather_lambda.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        # Query reads the last 24 hours for the chart in latest.json.
        Action   = ["dynamodb:PutItem", "dynamodb:Query"]
        Resource = aws_dynamodb_table.weather.arn
      },
      {
        Effect   = "Allow"
        Action   = ["s3:PutObject"]
        Resource = "arn:aws:s3:::${var.site_bucket_name}/weather/*"
      },
      {
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${aws_cloudwatch_log_group.weather_ingest.arn}:*"
      }
    ]
  })
}

resource "aws_lambda_function" "weather_ingest" {
  function_name = local.function_name
  role          = aws_iam_role.weather_lambda.arn
  runtime       = "python3.13"
  handler       = "handler.handler"
  architectures = ["arm64"] # ~20% cheaper than x86 per GB-second
  memory_size   = 128
  timeout       = 15

  filename         = data.archive_file.weather_ingest.output_path
  source_code_hash = data.archive_file.weather_ingest.output_base64sha256

  environment {
    variables = {
      TABLE_NAME    = aws_dynamodb_table.weather.name
      SITE_BUCKET   = var.site_bucket_name
      LATEST_KEY    = "weather/latest.json"
      LOCATION_NAME = var.location_name
      LATITUDE      = var.latitude
      LONGITUDE     = var.longitude
      HEARTBEAT_URL = var.heartbeat_url
    }
  }

  depends_on = [aws_cloudwatch_log_group.weather_ingest]

  # After the first apply, code updates come from GitHub Actions, not Terraform.
  lifecycle {
    ignore_changes = [filename, source_code_hash]
  }
}

# --------------------------------------------------------------- Scheduler

resource "aws_iam_role" "scheduler" {
  name = "${local.function_name}-scheduler-role"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "scheduler.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy" "scheduler" {
  name = "${local.function_name}-scheduler-policy"
  role = aws_iam_role.scheduler.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = "lambda:InvokeFunction"
      Resource = aws_lambda_function.weather_ingest.arn
    }]
  })
}

resource "aws_scheduler_schedule" "weather_hourly" {
  name                = "${local.function_name}-hourly"
  schedule_expression = var.schedule_expression

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = aws_lambda_function.weather_ingest.arn
    role_arn = aws_iam_role.scheduler.arn

    retry_policy {
      maximum_retry_attempts = 2
    }
  }
}
