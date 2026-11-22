data "archive_file" "attachment_processor" {
  type        = "zip"
  source_file = "${path.module}/../lambda/process_attachment/handler.py"
  output_path = "${path.module}/process_attachment.zip"
}

resource "aws_lambda_function" "attachment_processor" {
  function_name = "${local.name_prefix}-attachment-processor"
  description   = "Validates ticket attachments uploaded to S3 and tags them with a verdict"

  role             = aws_iam_role.lambda.arn
  runtime          = "python3.12"
  handler          = "handler.handler"
  filename         = data.archive_file.attachment_processor.output_path
  source_code_hash = data.archive_file.attachment_processor.output_base64sha256

  timeout       = 30
  memory_size   = 256
  architectures = ["x86_64"]

  environment {
    variables = {
      MAX_UPLOAD_BYTES   = tostring(var.max_upload_bytes)
      ALLOWED_EXTENSIONS = join(",", var.allowed_extensions)
    }
  }

  tags = { Name = "${local.name_prefix}-attachment-processor" }

  depends_on = [
    aws_cloudwatch_log_group.lambda,
    aws_iam_role_policy.lambda,
    aws_iam_role_policy_attachment.lambda_logs,
  ]
}

resource "aws_lambda_permission" "allow_s3" {
  statement_id   = "AllowS3ObjectCreated"
  action         = "lambda:InvokeFunction"
  function_name  = aws_lambda_function.attachment_processor.function_name
  principal      = "s3.amazonaws.com"
  source_arn     = aws_s3_bucket.attachments.arn
  source_account = local.account_id
}

resource "aws_s3_bucket_notification" "attachments" {
  bucket = aws_s3_bucket.attachments.id

  lambda_function {
    id                  = "ticket-attachments"
    lambda_function_arn = aws_lambda_function.attachment_processor.arn
    events              = ["s3:ObjectCreated:*"]
    filter_prefix       = "tickets/"
  }

  depends_on = [aws_lambda_permission.allow_s3]
}
