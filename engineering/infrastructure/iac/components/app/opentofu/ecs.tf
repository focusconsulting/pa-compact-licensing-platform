# ECS Cluster
resource "aws_ecs_cluster" "app_cluster" {
  name = "${var.environment_name}-${local.application_name}-ecs-cluster"

  setting {
    name  = "containerInsights"
    value = "enabled"
  }
}

# CloudWatch Log Group for API container logs
resource "aws_cloudwatch_log_group" "api_logs" {
  name              = "/ecs/${local.application_name}/${var.environment_name}/api"
  retention_in_days = 365
  kms_key_id        = aws_kms_key.data.arn
}

# CloudWatch log group for the metrics written by the ADOT collector (the AWS Distro for
# OpenTelemetry, which runs beside the API). Created here so that it has a retention
# period; the group AWS would create on its own keeps logs forever.
resource "aws_cloudwatch_log_group" "api_metrics" {
  name              = "/ecs/${local.application_name}/${var.environment_name}/api/metrics"
  retention_in_days = 365
  kms_key_id        = aws_kms_key.data.arn
}

# IAM Role for ECS
# task execution role (image pull + log delivery)
resource "aws_iam_role" "ecs_task_execution_role" {
  name = "${var.environment_name}-${local.application_name}-ecs-task-execution-role"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action    = "sts:AssumeRole"
      Effect    = "Allow"
      Principal = { Service = "ecs-tasks.amazonaws.com" }
    }]
  })
}

# Attach AWS-managed policy so ECS can pull from ECR and write to CloudWatch Logs
resource "aws_iam_role_policy_attachment" "ecs_task_execution_policy" {
  role       = aws_iam_role.ecs_task_execution_role.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

# Allow the execution role to read DB credentials from Secrets Manager and ADOT config from SSM
resource "aws_iam_policy" "ecs_secrets_policy" {
  name        = "${var.environment_name}-ecs-secrets-policy"
  description = "Allow ECS tasks to read DB, Cognito, SES SMTP, and FSMB secrets and ADOT config"
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = "secretsmanager:GetSecretValue"
        Resource = [
          aws_secretsmanager_secret.db_credentials.arn,
          aws_secretsmanager_secret.cognito_config.arn,
          aws_secretsmanager_secret.ses_smtp.arn,
          aws_secretsmanager_secret.fsmb_credentials.arn,
        ]
      },
      {
        Effect   = "Allow"
        Action   = "ssm:GetParameters"
        Resource = aws_ssm_parameter.adot_config.arn
      },
      {
        # The secrets and the parameter are encrypted with the environment's key.
        Effect   = "Allow"
        Action   = "kms:Decrypt"
        Resource = aws_kms_key.data.arn
      },
    ]
  })
}

resource "aws_iam_role_policy_attachment" "ecs_secrets_attachment" {
  role       = aws_iam_role.ecs_task_execution_role.name
  policy_arn = aws_iam_policy.ecs_secrets_policy.arn
}

# Task role: assumed by the running container process (needed for ADOT to call X-Ray, CloudWatch, SSM)
resource "aws_iam_role" "ecs_task_role" {
  name = "${var.environment_name}-${local.application_name}-ecs-task-role"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action    = "sts:AssumeRole"
      Effect    = "Allow"
      Principal = { Service = "ecs-tasks.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy" "ecs_task_otel" {
  name = "${var.environment_name}-${local.application_name}-otel-policy"
  role = aws_iam_role.ecs_task_role.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "XRay"
        Effect = "Allow"
        Action = [
          "xray:PutTraceSegments",
          "xray:PutTelemetryRecords",
          "xray:GetSamplingRules",
          "xray:GetSamplingTargets",
          "xray:GetSamplingStatisticSummaries",
        ]
        Resource = "*"
      },
      {
        # The collector writes metrics as embedded-metric-format log events (adot-config.yaml).
        Sid    = "MetricsLogGroup"
        Effect = "Allow"
        Action = [
          "logs:CreateLogStream",
          "logs:PutLogEvents",
          "logs:DescribeLogStreams",
        ]
        Resource = "${aws_cloudwatch_log_group.api_metrics.arn}:*"
      },
      {
        Sid      = "AdotConfig"
        Effect   = "Allow"
        Action   = "ssm:GetParameters"
        Resource = aws_ssm_parameter.adot_config.arn
      },
    ]
  })
}

# ADOT collector config stored in SSM; loaded at container startup via --config=ssm:<name>
resource "aws_ssm_parameter" "adot_config" {
  name   = "/${var.environment_name}/${local.application_name}/adot-config"
  type   = "SecureString"
  key_id = aws_kms_key.data.arn
  value = templatefile("${path.module}/adot-config.yaml", {
    environment = var.environment_name
  })
}

# ECS Task Definition for the API
resource "aws_ecs_task_definition" "api_task" {
  family                   = "${var.environment_name}-${local.application_name}-api-task" # Task family name
  execution_role_arn       = aws_iam_role.ecs_task_execution_role.arn                     # Use the execution role
  task_role_arn            = aws_iam_role.ecs_task_role.arn                               # Used by ADOT for X-Ray/CloudWatch/SSM
  requires_compatibilities = ["FARGATE"]                                                  # Use Fargate for serverless compute
  network_mode             = "awsvpc"                                                     # Assign dedicated network interfaces
  cpu                      = "512"                                                        # Bumped from 256 to accommodate ADOT sidecar
  memory                   = "1024"                                                       # Bumped from 512 to accommodate ADOT sidecar

  container_definitions = jsonencode([
    {
      name      = "${local.application_name}-api"
      image     = "${var.repo_name}:${var.image_tag}"
      essential = true
      # Nothing in the image can be changed at run time. What must be written (the TLS
      # certificate, gunicorn's heartbeat files) goes to memory, as does TMPDIR.
      readonlyRootFilesystem = true
      portMappings = [
        {
          containerPort = 8000
          hostPort      = 8000
          protocol      = "tcp"
        }
      ]
      environment = [
        { name = "DB_HOST", value = aws_rds_cluster.rds_aurora_cluster.endpoint },
        { name = "DB_PORT", value = tostring(local.db_port) },
        { name = "DB_NAME", value = local.db_name },
        { name = "ENVIRONMENT", value = upper(var.environment_name) },
        { name = "APP_VERSION", value = var.image_tag },
        { name = "LOG_LEVEL", value = var.log_level },
        { name = "OTEL_ENABLED", value = "true" },
        { name = "CORS_ORIGINS", value = jsonencode(["https://${var.dns_name}"]) },
        { name = "S3_REGION", value = var.aws_region },
        { name = "S3_DOCUMENTS_BUCKET", value = aws_s3_bucket.documents.id },
        { name = "DB_CA_FILE", value = local.db_ca_file },
        { name = "TMPDIR", value = "/dev/shm" },
      ]
      secrets = [
        {
          name      = "DB_USER"
          valueFrom = "${aws_secretsmanager_secret.db_credentials.arn}:username::"
        },
        {
          name      = "DB_PASSWORD"
          valueFrom = "${aws_secretsmanager_secret.db_credentials.arn}:password::"
        },
        {
          name      = "COGNITO_USER_POOL_ID"
          valueFrom = "${aws_secretsmanager_secret.cognito_config.arn}:user_pool_id::"
        },
        {
          name      = "COGNITO_CLIENT_ID"
          valueFrom = "${aws_secretsmanager_secret.cognito_config.arn}:client_id::"
        },
        {
          name      = "COGNITO_PA_USER_POOL_ID"
          valueFrom = "${aws_secretsmanager_secret.cognito_config.arn}:pa_user_pool_id::"
        },
        {
          name      = "COGNITO_PA_CLIENT_ID"
          valueFrom = "${aws_secretsmanager_secret.cognito_config.arn}:pa_client_id::"
        },
        {
          name      = "COGNITO_REGION"
          valueFrom = "${aws_secretsmanager_secret.cognito_config.arn}:region::"
        },
      ]
      healthCheck = {
        # Use /live (not /ready) — liveness checks whether the process is alive,
        # not whether dependencies are reachable. Using /ready here causes ECS to
        # kill and restart tasks whenever the DB is slow, creating restart loops
        # and slow deployments. The ALB /ready check gates traffic separately.
        # The API serves TLS with a certificate it makes at start
        # (licensing_api/serve.py); the check trusts exactly that certificate.
        command     = ["CMD-SHELL", "python -c \"import ssl, urllib.request; urllib.request.urlopen('https://localhost:8000/api/health/live', context=ssl.create_default_context(cafile='/dev/shm/licensing-api-tls/cert.pem'))\""]
        interval    = 30
        timeout     = 5
        retries     = 3
        startPeriod = 60
      }
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          "awslogs-group"         = aws_cloudwatch_log_group.api_logs.name
          "awslogs-region"        = var.aws_region
          "awslogs-stream-prefix" = "ecs"
        }
      }
      # Wait for ADOT to be accepting connections before the app starts sending spans
      dependsOn = [{ containerName = "adot-collector", condition = "START" }]
    },
    {
      # ADOT sidecar: config injected via AOT_CONFIG_CONTENT env var (ECS fetches SSM value at startup).
      # --config=ssm: scheme is unsupported in v0.43.2; AOT_CONFIG_CONTENT is the documented ECS approach.
      name                   = "adot-collector"
      image                  = "public.ecr.aws/aws-observability/aws-otel-collector:v0.43.2"
      essential              = false
      readonlyRootFilesystem = true
      secrets                = [{ name = "AOT_CONFIG_CONTENT", valueFrom = aws_ssm_parameter.adot_config.arn }]
      portMappings = [
        { containerPort = 4317, hostPort = 4317, protocol = "tcp" }, # OTLP gRPC
        { containerPort = 4318, hostPort = 4318, protocol = "tcp" }, # OTLP HTTP
      ]
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          "awslogs-group"         = aws_cloudwatch_log_group.api_logs.name
          "awslogs-region"        = var.aws_region
          "awslogs-stream-prefix" = "adot"
        }
      }
    },
  ])
}

# Application Load Balancer (ALB)
resource "aws_lb" "api_alb" {
  name               = "${var.environment_name}-${local.application_name}-api-alb"
  internal           = true
  load_balancer_type = "application"
  security_groups    = [aws_security_group.alb_sg.id]
  subnets            = var.private_subnet_ids

  drop_invalid_header_fields = true
  enable_deletion_protection = var.deletion_protection

  access_logs {
    bucket  = aws_s3_bucket.logs.id
    prefix  = "alb"
    enabled = true
  }

  depends_on = [aws_s3_bucket_policy.logs]
}

resource "aws_lb_listener" "api_listener" {
  load_balancer_arn = aws_lb.api_alb.arn
  port              = 443
  protocol          = "HTTPS"
  ssl_policy        = "ELBSecurityPolicy-TLS13-1-2-2021-06"
  certificate_arn   = var.acm_certificate_arn

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.api_target_group.arn
  }
}

resource "aws_lb_target_group" "api_target_group" {
  # Target group names are capped at 32 characters; "staging-licensing-api-target-group" is 34.
  name = "${var.environment_name}-${local.application_name}-api-https"
  port = 8000
  # The load balancer encrypts to the task but does not validate its certificate.
  protocol    = "HTTPS"
  vpc_id      = var.vpc_id
  target_type = "ip"

  health_check {
    healthy_threshold   = 3  # Mark healthy after 3 successful checks
    interval            = 30 # Check every 30 seconds
    protocol            = "HTTPS"
    matcher             = "200"               # Look for HTTP 200 responses
    timeout             = 3                   # Timeout after 3 seconds
    path                = "/api/health/ready" # Health check endpoint
    unhealthy_threshold = 2                   # Mark unhealthy after 2 failed checks
  }

  # A protocol change replaces the group while the listener still forwards to it.
  lifecycle {
    create_before_destroy = true
  }
}

# ECS Service for deploying the API
resource "aws_ecs_service" "api_service" {
  name            = "${var.environment_name}-${local.application_name}-api-service" # ECS service name
  cluster         = aws_ecs_cluster.app_cluster.id                                  # Associate with the ECS cluster
  task_definition = aws_ecs_task_definition.api_task.arn                            # Use the task definition
  launch_type     = "FARGATE"                                                       # Use Fargate for serverless compute

  network_configuration {
    subnets          = var.private_subnet_ids
    security_groups  = [aws_security_group.ecs_sg.id]
    assign_public_ip = false
  }

  load_balancer {
    target_group_arn = aws_lb_target_group.api_target_group.arn # Forward traffic to the target group
    container_name   = "${local.application_name}-api"
    container_port   = 8000
  }

  desired_count = 1 # Initial count; managed by auto-scaling after first deploy

  lifecycle {
    # Auto-scaling owns the count after the first apply.
    ignore_changes = [desired_count]
  }
}

# Registers the ECS service as a scalable target
resource "aws_appautoscaling_target" "api_service" {
  # A range of 0 to 0 is how a paused API stops: the autoscaler, not desired_count, owns the count.
  max_capacity       = local.paused ? 0 : var.ecs_max_capacity
  min_capacity       = local.paused ? 0 : 1
  resource_id        = "service/${aws_ecs_cluster.app_cluster.name}/${aws_ecs_service.api_service.name}"
  scalable_dimension = "ecs:service:DesiredCount"
  service_namespace  = "ecs"

  # On resume the API starts once the database instance is back; on pause it stops first.
  depends_on = [aws_rds_cluster_instance.cluster_instances]
}

# Target-tracking policy: scale out when average CPU > 70%, scale in automatically
resource "aws_appautoscaling_policy" "api_cpu_scaling" {
  name               = "${var.environment_name}-${local.application_name}-cpu-scaling"
  policy_type        = "TargetTrackingScaling"
  resource_id        = aws_appautoscaling_target.api_service.resource_id
  scalable_dimension = aws_appautoscaling_target.api_service.scalable_dimension
  service_namespace  = aws_appautoscaling_target.api_service.service_namespace

  target_tracking_scaling_policy_configuration {
    predefined_metric_specification {
      predefined_metric_type = "ECSServiceAverageCPUUtilization"
    }
    target_value       = 70.0
    scale_in_cooldown  = 300 # wait 5 min before scaling back in
    scale_out_cooldown = 60  # allow rapid scale-out
  }
}
