# Devices (Thing + policy on an existing certificate) and the IoT Rule -> SQS
#
# Certificates are created outside Terraform (AWS console or CLI) and kept in
# .local/certs/<device_id>/device_cert.crt, so cert and key stay out of state.
# Terraform only reads the cert file to find its AWS certificate ID.

data "external" "cert_id" {
  for_each = local.devices
  program  = ["python", "${path.module}/cert_id.py", "${local.certs_dir}/${each.key}/device_cert.crt"]
}

locals {
  cert_arn = {
    for k, c in data.external.cert_id :
    k => "arn:aws:iot:${var.region}:${data.aws_caller_identity.me.account_id}:cert/${c.result.id}"
  }
}

# One Thing per device that has a certificate.
resource "aws_iot_thing" "device" {
  for_each = local.devices
  name     = each.value.thing_name
}

# A device may connect only with its own client ID and publish only to its own topic.
resource "aws_iot_policy" "device" {
  for_each = local.devices
  name     = "${local.prefix}-${each.key}"

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = "iot:Connect"
        Resource = "arn:aws:iot:${var.region}:${data.aws_caller_identity.me.account_id}:client/${each.value.client_id}"
      },
      {
        Effect   = "Allow"
        Action   = "iot:Publish"
        Resource = "arn:aws:iot:${var.region}:${data.aws_caller_identity.me.account_id}:topic/cc/${local.env}/${each.key}/telemetry"
      },
    ]
  })
}

resource "aws_iot_policy_attachment" "device" {
  for_each = local.devices
  policy   = aws_iot_policy.device[each.key].name
  target   = local.cert_arn[each.key]
}

resource "aws_iot_thing_principal_attachment" "device" {
  for_each  = local.devices
  thing     = aws_iot_thing.device[each.key].name
  principal = local.cert_arn[each.key]
}

# Rule: wrap the device payload in the trusted envelope expected by the consumer (cloud/validation.py).
resource "aws_iot_topic_rule" "telemetry" {
  name        = "cc_${local.env}_telemetry" # rule names allow only letters, digits and _
  enabled     = true
  sql_version = "2016-03-23"
  sql         = "SELECT encode(*, 'base64') AS payload_b64, clientid() AS client_id, topic() AS topic, timestamp() AS rule_received_ms FROM 'cc/${local.env}/+/telemetry'"

  sqs {
    queue_url  = aws_sqs_queue.telemetry.url
    role_arn   = aws_iam_role.iot_rule.arn
    use_base64 = false
  }

  # If the Rule cannot send to SQS (e.g. missing permission), the error goes to this log group.
  error_action {
    cloudwatch_logs {
      log_group_name = aws_cloudwatch_log_group.rule_errors.name
      role_arn       = aws_iam_role.iot_rule.arn
    }
  }
}

resource "aws_cloudwatch_log_group" "rule_errors" {
  name              = "/cc/${local.env}/iot-rule-errors"
  retention_in_days = 30
}

resource "aws_iam_role" "iot_rule" {
  name = "${local.prefix}-iot-rule"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "iot.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy" "iot_rule" {
  name = "rule-actions"
  role = aws_iam_role.iot_rule.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = "sqs:SendMessage"
        Resource = aws_sqs_queue.telemetry.arn
      },
      {
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams"]
        Resource = "${aws_cloudwatch_log_group.rule_errors.arn}:*"
      },
    ]
  })
}
