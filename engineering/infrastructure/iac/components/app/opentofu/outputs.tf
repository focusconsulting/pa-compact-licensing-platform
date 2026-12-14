output "cloudfront_domain_name" {
  description = "CloudFront distribution domain name (public entry point for both frontend and API)"
  value       = aws_cloudfront_distribution.frontend_distribution.domain_name
}

# Calls to the API must use this address, not the CloudFront domain above: CloudFront passes the
# address on to the load balancer, whose certificate covers only this one, so it cannot connect
# for a call to the CloudFront domain and answers 502.
output "site_url" {
  description = "The address of the site and its API"
  value       = "https://${var.dns_name}"
}

output "cloudfront_distribution_id" {
  description = "CloudFront distribution ID — used for cache invalidation in the client deploy workflow (CLOUDFRONT_DISTRIBUTION_ID GitHub variable)"
  value       = aws_cloudfront_distribution.frontend_distribution.id
}

output "alb_dns_name" {
  description = "Internal ALB DNS name (accessible only from within the VPC)"
  value       = aws_lb.api_alb.dns_name
}

output "rds_endpoint" {
  description = "Aurora cluster writer endpoint"
  value       = aws_rds_cluster.rds_aurora_cluster.endpoint
}

output "rds_reader_endpoint" {
  description = "Aurora cluster reader endpoint"
  value       = aws_rds_cluster.rds_aurora_cluster.reader_endpoint
}

output "ecs_cluster_name" {
  description = "ECS cluster name"
  value       = aws_ecs_cluster.app_cluster.name
}

output "client_assets_bucket" {
  description = "S3 bucket name for deploying the Next.js static export"
  value       = aws_s3_bucket.client_assets.bucket
}



output "cloudwatch_log_group" {
  description = "CloudWatch log group for API container logs"
  value       = aws_cloudwatch_log_group.api_logs.name
}

output "cognito_user_pool_id" {
  description = "Cognito User Pool ID"
  value       = aws_cognito_user_pool.main.id
}

output "cognito_client_id" {
  description = "Cognito App Client ID"
  value       = aws_cognito_user_pool_client.web.id
}

output "cognito_pa_user_pool_id" {
  description = "Cognito user pool ID for PAs"
  value       = aws_cognito_user_pool.pa.id
}

output "cognito_pa_client_id" {
  description = "Cognito app client ID for PAs"
  value       = aws_cognito_user_pool_client.pa_web.id
}

output "cognito_user_import_role_arn" {
  description = "IAM role ARN for Cognito user import CloudWatch logging"
  value       = aws_iam_role.cognito_user_import.arn
}

output "worker_service_name" {
  description = "The Worker's ECS service; CI deploys new images to it"
  value       = aws_ecs_service.worker_service.name
}

output "worker_task_definition_family" {
  description = "The Worker's task definition family"
  value       = aws_ecs_task_definition.worker_task.family
}

output "jobs_task_definition_family" {
  description = "The scheduled jobs' task definition family; CI registers a revision per deploy"
  value       = aws_ecs_task_definition.jobs_task.family
}

output "documents_bucket" {
  description = "S3 bucket holding uploaded documents, scanned by GuardDuty Malware Protection"
  value       = aws_s3_bucket.documents.bucket
}

output "image_tag" {
  description = "The commit SHA whose API image runs; `just pause` and `just resume` reapply it"
  value       = var.image_tag
}

output "repo_name" {
  description = "The repository the API image comes from; `just pause` and `just resume` reapply it"
  value       = var.repo_name
}

output "paused_parameter" {
  description = "The SSM parameter `just pause` and `just resume` write"
  value       = aws_ssm_parameter.paused.name
}
