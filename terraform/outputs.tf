output "app_url" {
  description = "Public URL of the TicketDesk UI."
  value       = "http://${aws_eip.app.public_ip}"
}

output "instance_id" {
  description = "EC2 instance running the application (for deploy.py)."
  value       = aws_instance.app.id
}

output "admin_cidr" {
  description = "CIDR currently allowed to reach the instance."
  value       = local.admin_cidr
}

output "attachments_bucket" {
  description = "Private bucket for ticket attachments."
  value       = aws_s3_bucket.attachments.id
}

output "artifacts_bucket" {
  description = "Bucket that deploy.py uploads release zips to."
  value       = aws_s3_bucket.artifacts.id
}

output "rds_endpoint" {
  description = "Private RDS endpoint (not reachable from the internet)."
  value       = aws_db_instance.main.address
}

output "attachment_processor_function" {
  description = "S3-triggered Lambda function name."
  value       = aws_lambda_function.attachment_processor.function_name
}

output "alarms_topic_arn" {
  description = "SNS topic for CloudWatch alarms."
  value       = aws_sns_topic.alarms.arn
}

output "ssm_parameter_prefix" {
  description = "Prefix of the SSM parameters read at boot."
  value       = local.ssm_prefix
}

output "start_session_command" {
  description = "Open a shell on the instance without opening SSH."
  value       = "aws ssm start-session --target ${aws_instance.app.id} --region ${var.aws_region}"
}

output "deploy_command" {
  description = "Release the current working tree to the instance."
  value       = "python scripts/deploy.py --bucket ${aws_s3_bucket.artifacts.id} --instance-id ${aws_instance.app.id} --region ${var.aws_region}"
}
