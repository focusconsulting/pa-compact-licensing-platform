# The Worker and the scheduled jobs. Both run the API's container image with a
# different start command, so there is one image to build and deploy.
# The Worker is a background process that runs all the time: it delivers events,
# sends email, records malware scans, and creates staff sign-in accounts in Cognito. Each scheduled job is a task that EventBridge Scheduler starts, and that
# stops when the job finishes (scheduler.tf).

locals {
  worker_container_name = "${local.application_name}-worker"
  jobs_container_name   = "${local.application_name}-jobs"

  worker_environment = [
    { name = "DB_HOST", value = aws_rds_cluster.rds_aurora_cluster.endpoint },
    { name = "DB_PORT", value = tostring(local.db_port) },
    { name = "DB_NAME", value = local.db_name },
    { name = "ENVIRONMENT", value = upper(var.environment_name) },
    { name = "LOG_LEVEL", value = var.log_level },
    { name = "DB_CA_FILE", value = local.db_ca_file },
    # The root filesystem is read-only; anything temporary goes to memory.
    { name = "TMPDIR", value = "/dev/shm" },
    { name = "SMTP_HOST", value = "email-smtp.${var.aws_region}.amazonaws.com" },
    { name = "SMTP_PORT", value = "587" },
    { name = "SMTP_STARTTLS", value = "true" },
    { name = "EMAIL_FROM_ADDRESS", value = "no-reply@${local.email_domain}" },
    { name = "CLIENT_BASE_URL", value = "https://${var.dns_name}" },
    { name = "COMMISSION_OPS_EMAIL", value = var.commission_ops_email },
    { name = "S3_REGION", value = var.aws_region },
    { name = "S3_DOCUMENTS_BUCKET", value = aws_s3_bucket.documents.id },
    { name = "FSMB_API_URL", value = var.fsmb_api_url },
  ]

  worker_secrets = [
    { name = "DB_USER", valueFrom = "${aws_secretsmanager_secret.db_credentials.arn}:username::" },
    { name = "DB_PASSWORD", valueFrom = "${aws_secretsmanager_secret.db_credentials.arn}:password::" },
    { name = "SMTP_USERNAME", valueFrom = "${aws_secretsmanager_secret.ses_smtp.arn}:username::" },
    { name = "SMTP_PASSWORD", valueFrom = "${aws_secretsmanager_secret.ses_smtp.arn}:password::" },
    { name = "FSMB_CLIENT_ID", valueFrom = "${aws_secretsmanager_secret.fsmb_credentials.arn}:client_id::" },
    { name = "FSMB_CLIENT_SECRET", valueFrom = "${aws_secretsmanager_secret.fsmb_credentials.arn}:client_secret::" },
    { name = "COGNITO_USER_POOL_ID", valueFrom = "${aws_secretsmanager_secret.cognito_config.arn}:user_pool_id::" },
    { name = "COGNITO_PA_USER_POOL_ID", valueFrom = "${aws_secretsmanager_secret.cognito_config.arn}:pa_user_pool_id::" },
    { name = "COGNITO_REGION", valueFrom = "${aws_secretsmanager_secret.cognito_config.arn}:region::" },
  ]
}

resource "aws_cloudwatch_log_group" "worker_logs" {
  name              = "/ecs/${local.application_name}/${var.environment_name}/worker"
  retention_in_days = 365
  kms_key_id        = aws_kms_key.data.arn
}

resource "aws_cloudwatch_log_group" "jobs_logs" {
  name              = "/ecs/${local.application_name}/${var.environment_name}/jobs"
  retention_in_days = 365
  kms_key_id        = aws_kms_key.data.arn
}

resource "aws_ecs_task_definition" "worker_task" {
  family                   = "${var.environment_name}-${local.application_name}-worker-task"
  execution_role_arn       = aws_iam_role.ecs_task_execution_role.arn
  task_role_arn            = aws_iam_role.ecs_task_role.arn
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = "256"
  memory                   = "512"

  container_definitions = jsonencode([
    {
      name                   = local.worker_container_name
      image                  = "${var.repo_name}:${var.image_tag}"
      essential              = true
      command                = ["python", "-m", "licensing_api.worker"]
      readonlyRootFilesystem = true
      environment            = local.worker_environment
      secrets                = local.worker_secrets
      # Seconds ECS waits, after asking the Worker to stop, before it kills the Worker.
      # The Worker uses the time to finish the event it is delivering.
      stopTimeout = 60
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          "awslogs-group"         = aws_cloudwatch_log_group.worker_logs.name
          "awslogs-region"        = var.aws_region
          "awslogs-stream-prefix" = "ecs"
        }
      }
    },
  ])
}

resource "aws_ecs_task_definition" "jobs_task" {
  family                   = "${var.environment_name}-${local.application_name}-jobs-task"
  execution_role_arn       = aws_iam_role.ecs_task_execution_role.arn
  task_role_arn            = aws_iam_role.ecs_task_role.arn
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = "256"
  memory                   = "512"

  container_definitions = jsonencode([
    {
      name                   = local.jobs_container_name
      image                  = "${var.repo_name}:${var.image_tag}"
      essential              = true
      readonlyRootFilesystem = true
      # Each schedule overrides the command with `run <job>`; on its own this lists the jobs.
      command     = ["python", "-m", "licensing_api.jobs", "--help"]
      environment = local.worker_environment
      secrets     = local.worker_secrets
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          "awslogs-group"         = aws_cloudwatch_log_group.jobs_logs.name
          "awslogs-region"        = var.aws_region
          "awslogs-stream-prefix" = "ecs"
        }
      }
    },
  ])
}

resource "aws_ecs_service" "worker_service" {
  name            = "${var.environment_name}-${local.application_name}-worker-service"
  cluster         = aws_ecs_cluster.app_cluster.id
  task_definition = aws_ecs_task_definition.worker_task.arn
  launch_type     = "FARGATE"
  # One Worker is enough for the expected volume. More could run at the same time
  # without delivering an event twice, because a Worker locks each event it takes.
  desired_count = local.paused ? 0 : 1

  network_configuration {
    subnets          = var.private_subnet_ids
    security_groups  = [aws_security_group.ecs_sg.id]
    assign_public_ip = false
  }

  # Starts after the database instance on resume, and stops before it on pause.
  depends_on = [aws_rds_cluster_instance.cluster_instances]
}
