terraform {
  required_version = ">= 1.5"
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 6.0" }
  }
}
variable "region" {
  type = string
  default = "ap-south-1"
}
provider "aws" {
  region = var.region
  default_tags {
    tags = { Project = "CloudVaultAI" }
  }
}
data "aws_caller_identity" "current" {}
resource "aws_s3_bucket" "files" {
  bucket_prefix = "cloudvault-ai-"
}
resource "aws_s3_bucket_public_access_block" "files" {
  bucket = aws_s3_bucket.files.id
  block_public_acls = true
  block_public_policy = true
  ignore_public_acls = true
  restrict_public_buckets = true
}
resource "aws_s3_bucket_versioning" "files" {
  bucket = aws_s3_bucket.files.id
  versioning_configuration { status = "Enabled" }
}
resource "aws_s3_bucket_server_side_encryption_configuration" "files" {
  bucket = aws_s3_bucket.files.id
  rule {
    apply_server_side_encryption_by_default { sse_algorithm = "AES256" }
  }
}
resource "aws_dynamodb_table" "metadata" {
  name = "cloudvault-ai-metadata"
  billing_mode = "PAY_PER_REQUEST"
  hash_key = "id"
  attribute {
    name = "id"
    type = "S"
  }
}
resource "aws_iam_role" "lambda" {
  name_prefix = "cloudvault-ai-lambda-"
  assume_role_policy = jsonencode({Version="2012-10-17",Statement=[{Effect="Allow",Principal={Service="lambda.amazonaws.com"},Action="sts:AssumeRole"}]})
}
resource "aws_iam_role_policy" "lambda" {
  role = aws_iam_role.lambda.id
  policy = jsonencode({Version="2012-10-17",Statement=[
    {Effect="Allow",Action=["s3:GetObject","s3:GetObjectVersion","s3:PutObject"],Resource="${aws_s3_bucket.files.arn}/documents/*"},
    {Effect="Allow",Action=["dynamodb:GetItem","dynamodb:PutItem","dynamodb:UpdateItem","dynamodb:Scan"],Resource=aws_dynamodb_table.metadata.arn},
    {Effect="Allow",Action=["logs:CreateLogStream","logs:PutLogEvents"],Resource="arn:aws:logs:${var.region}:${data.aws_caller_identity.current.account_id}:log-group:/aws/lambda/cloudvault-ai-*:*"}
  ]})
}
resource "aws_cloudwatch_log_group" "lambda" {
  for_each = toset(["api","processor"])
  name = "/aws/lambda/cloudvault-ai-${each.key}"
  retention_in_days = 7
}
resource "aws_lambda_function" "functions" {
  for_each = {api="api",processor="process"}
  function_name = "cloudvault-ai-${each.key}"
  role = aws_iam_role.lambda.arn
  handler = "cloud_handler.${each.value}"
  runtime = "python3.12"
  filename = "${path.module}/lambda.zip"
  source_code_hash = filebase64sha256("${path.module}/lambda.zip")
  memory_size = 256
  timeout = each.key == "processor" ? 60 : 25
  environment {
    variables = {BUCKET_NAME=aws_s3_bucket.files.id,TABLE_NAME=aws_dynamodb_table.metadata.name}
  }
  depends_on = [aws_cloudwatch_log_group.lambda,aws_iam_role_policy.lambda]
}
resource "aws_lambda_permission" "s3" {
  statement_id = "AllowS3"
  action = "lambda:InvokeFunction"
  function_name = aws_lambda_function.functions["processor"].function_name
  principal = "s3.amazonaws.com"
  source_arn = aws_s3_bucket.files.arn
  source_account = data.aws_caller_identity.current.account_id
}
resource "aws_s3_bucket_notification" "upload" {
  bucket = aws_s3_bucket.files.id
  lambda_function {
    lambda_function_arn = aws_lambda_function.functions["processor"].arn
    events = ["s3:ObjectCreated:*"]
    filter_prefix = "documents/"
  }
  depends_on = [aws_lambda_permission.s3]
}
resource "aws_apigatewayv2_api" "api" {
  name = "cloudvault-ai"
  protocol_type = "HTTP"
}
resource "aws_apigatewayv2_integration" "api" {
  api_id = aws_apigatewayv2_api.api.id
  integration_type = "AWS_PROXY"
  integration_uri = aws_lambda_function.functions["api"].invoke_arn
  payload_format_version = "2.0"
}
resource "aws_apigatewayv2_route" "api" {
  for_each = toset(["GET /files","POST /files","GET /files/{id}/download"])
  api_id = aws_apigatewayv2_api.api.id
  route_key = each.key
  authorization_type = "AWS_IAM"
  target = "integrations/${aws_apigatewayv2_integration.api.id}"
}
resource "aws_apigatewayv2_stage" "api" {
  api_id = aws_apigatewayv2_api.api.id
  name = "$default"
  auto_deploy = true
  default_route_settings {
    throttling_burst_limit = 10
    throttling_rate_limit = 5
  }
}
resource "aws_lambda_permission" "api" {
  statement_id = "AllowApiGateway"
  action = "lambda:InvokeFunction"
  function_name = aws_lambda_function.functions["api"].function_name
  principal = "apigateway.amazonaws.com"
  source_arn = "${aws_apigatewayv2_api.api.execution_arn}/*/*"
}
output "api_url" { value = aws_apigatewayv2_api.api.api_endpoint }
output "bucket" { value = aws_s3_bucket.files.id }
output "table" { value = aws_dynamodb_table.metadata.name }
