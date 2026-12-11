# CloudWatch alarms (see docs/runbooks/alarms.md). State and history are in the console: CloudWatch -> Alarms.

# Consumer logs one JSON line per message: status COMPLETE (both stores written) or RETRY.
resource "aws_cloudwatch_log_metric_filter" "esp32_complete" {
  name           = "${local.prefix}-esp32-complete"
  log_group_name = aws_cloudwatch_log_group.consumer.name
  pattern        = "{ $.status = \"COMPLETE\" && $.device_id = \"esp32-01\" }"
  metric_transformation {
    name      = "Esp32CompleteMessages"
    namespace = "CC/${local.env}"
    value     = "1"
  }
}

resource "aws_cloudwatch_log_metric_filter" "retry" {
  name           = "${local.prefix}-consumer-retry"
  log_group_name = aws_cloudwatch_log_group.consumer.name
  pattern        = "{ $.status = \"RETRY\" }"
  metric_transformation {
    name      = "ConsumerRetries"
    namespace = "CC/${local.env}"
    value     = "1"
  }
}

resource "aws_cloudwatch_metric_alarm" "esp32_fresh" {
  alarm_name          = "${local.prefix}-esp32-no-fresh-sample"
  alarm_description   = "No esp32-01 message stored in both stores for 3 minutes. See docs/runbooks/alarms.md"
  evaluation_periods  = 3
  threshold           = 1
  comparison_operator = "LessThanThreshold"
  treat_missing_data  = "breaching" # no log line = no sample = violation

  # FILL turns a minute with no log line into 0, so the alarm does not look back to an older datapoint.
  metric_query {
    id          = "fresh"
    expression  = "FILL(m, 0)"
    return_data = true
  }
  metric_query {
    id = "m"
    metric {
      namespace   = "CC/${local.env}"
      metric_name = "Esp32CompleteMessages"
      stat        = "Sum"
      period      = 60
    }
  }
}

resource "aws_cloudwatch_metric_alarm" "consumer_retry" {
  alarm_name          = "${local.prefix}-consumer-retry"
  alarm_description   = "Consumer failed a message (invalid, conflict or store error). See docs/runbooks/alarms.md"
  namespace           = "CC/${local.env}"
  metric_name         = "ConsumerRetries"
  statistic           = "Sum"
  period              = 60
  evaluation_periods  = 1
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
}

resource "aws_cloudwatch_metric_alarm" "queue_age" {
  alarm_name          = "${local.prefix}-queue-age"
  alarm_description   = "Oldest message in the telemetry queue is 5 minutes old. See docs/runbooks/alarms.md"
  namespace           = "AWS/SQS"
  metric_name         = "ApproximateAgeOfOldestMessage"
  dimensions          = { QueueName = aws_sqs_queue.telemetry.name }
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 1
  threshold           = 300
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
}

resource "aws_cloudwatch_metric_alarm" "dlq" {
  alarm_name          = "${local.prefix}-dlq-not-empty"
  alarm_description   = "Messages in the DLQ. See docs/runbooks/alarms.md"
  namespace           = "AWS/SQS"
  metric_name         = "ApproximateNumberOfMessagesVisible"
  dimensions          = { QueueName = aws_sqs_queue.dlq.name }
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
}
