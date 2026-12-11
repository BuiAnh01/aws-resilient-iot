data "aws_iot_endpoint" "ats" {
  endpoint_type = "iot:Data-ATS"
}

output "env" {
  value = local.env
}

output "iot_endpoint" {
  description = "MQTT broker for firmware and simulator (port 8883)."
  value       = data.aws_iot_endpoint.ats.endpoint_address
}

output "devices" {
  description = "Devices managed in this environment (those with .local/certs/<device_id>/device_cert.crt)."
  value       = keys(local.devices)
}

output "queue_url" {
  value = aws_sqs_queue.telemetry.url
}

output "dlq_url" {
  value = aws_sqs_queue.dlq.url
}

output "lambda_name" {
  value = aws_lambda_function.consumer.function_name
}

output "table_name" {
  value = aws_dynamodb_table.telemetry.name
}

output "raw_bucket" {
  value = aws_s3_bucket.raw.bucket
}
