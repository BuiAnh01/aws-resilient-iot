# SQS -> Lambda consumer -> DynamoDB + S3 raw

resource "aws_sqs_queue" "dlq" {
  name                      = "${local.prefix}-telemetry-dlq"
  message_retention_seconds = 1209600 # 14 days
}

resource "aws_sqs_queue" "telemetry" {
  name                       = "${local.prefix}-telemetry"
  visibility_timeout_seconds = 60 # 6x the Lambda timeout

  # After 5 failed receives, SQS moves the message to the DLQ.
  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.dlq.arn
    maxReceiveCount     = 5
  })
}

resource "aws_dynamodb_table" "telemetry" {
  name         = "${local.prefix}-telemetry"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "pk"  # "{env}#{device_id}"
  range_key    = "seq" # sample sequence number

  attribute {
    name = "pk"
    type = "S"
  }

  attribute {
    name = "seq"
    type = "N"
  }

  ttl {
    attribute_name = "expires_at" # 30-day window set by the consumer
    enabled        = true
  }
}

# New buckets already block public access and encrypt with SSE-S3 by default.
resource "aws_s3_bucket" "raw" {
  bucket        = "${local.prefix}-raw-${data.aws_caller_identity.me.account_id}"
  force_destroy = local.env == "dev" # dev: `terraform destroy` also deletes the objects
}

resource "aws_cloudwatch_log_group" "consumer" {
  name              = "/aws/lambda/${local.prefix}-telemetry-consumer"
  retention_in_days = 30
}

resource "aws_iam_role" "consumer" {
  name = "${local.prefix}-consumer-lambda"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

# Only what the consumer code calls, only on this environment's resources.
resource "aws_iam_role_policy" "consumer" {
  name = "consumer"
  role = aws_iam_role.consumer.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"]
        Resource = aws_sqs_queue.telemetry.arn
      },
      {
        Effect   = "Allow"
        Action   = ["dynamodb:PutItem", "dynamodb:GetItem", "dynamodb:UpdateItem"]
        Resource = aws_dynamodb_table.telemetry.arn
      },
      {
        Effect   = "Allow"
        Action   = ["s3:PutObject", "s3:GetObject"]
        Resource = "${aws_s3_bucket.raw.arn}/raw/*"
      },
      {
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${aws_cloudwatch_log_group.consumer.arn}:*"
      },
    ]
  })
}

# infra/inventory.json ships as a Lambda layer (/opt/inventory.json), so the consumer trusts the
# same device list Terraform provisions, and adding a device needs no new consumer.zip.
data "archive_file" "inventory" {
  type        = "zip"
  output_path = "${path.module}/.terraform/inventory-${local.env}.zip"
  source {
    filename = "inventory.json"
    # The consumer rejects the whole list if any entry has another env, so ship only this env.
    content = jsonencode({
      schema_version = 1
      devices        = [for d in local.inventory.devices : d if d.env == local.env]
    })
  }
}

resource "aws_lambda_layer_version" "inventory" {
  layer_name          = "${local.prefix}-inventory"
  filename            = data.archive_file.inventory.output_path
  source_code_hash    = data.archive_file.inventory.output_base64sha256
  compatible_runtimes = ["python3.11"]
}

resource "aws_lambda_function" "consumer" {
  function_name    = "${local.prefix}-telemetry-consumer"
  role             = aws_iam_role.consumer.arn
  filename         = var.consumer_zip
  source_code_hash = filebase64sha256(var.consumer_zip)
  layers           = [aws_lambda_layer_version.inventory.arn]

  # Must match the zip (evidence T2.1): its compiled wheel (rpds) targets CPython 3.11 x86_64.
  handler       = "cloud.consumer.lambda_handler"
  runtime       = "python3.11"
  architectures = ["x86_64"]
  timeout       = 10
  memory_size   = 256

  environment {
    variables = {
      APP_ENV               = local.env
      DEVICE_INVENTORY_PATH = "/opt/inventory.json" # from the inventory layer
      DDB_TABLE             = aws_dynamodb_table.telemetry.name
      RAW_BUCKET            = aws_s3_bucket.raw.bucket
    }
  }

  depends_on = [aws_cloudwatch_log_group.consumer]
}

resource "aws_lambda_event_source_mapping" "telemetry" {
  event_source_arn        = aws_sqs_queue.telemetry.arn
  function_name           = aws_lambda_function.consumer.arn
  batch_size              = 10
  function_response_types = ["ReportBatchItemFailures"] # retry only failed messages

  # Lambda checks it can read the queue when the mapping is created.
  depends_on = [aws_iam_role_policy.consumer]
}
