# pull 방식 GitOps reconciler: EventBridge Scheduler 가 1분마다 Fargate 태스크로 실행한다.
resource "aws_ecs_task_definition" "reconciler" {
  family                   = "${var.name}-reconciler"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = 256
  memory                   = 512
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.reconciler.arn

  container_definitions = jsonencode([{
    name                   = "reconciler"
    image                  = "${aws_ecr_repository.this["ops"].repository_url}:${var.ops_image_tag}"
    essential              = true
    command                = ["reconciler", "apply"]
    readonlyRootFilesystem = true
    environment = [
      { name = "AWS_REGION", value = var.region },
      { name = "PLATFORM_PREFIX", value = var.name },
      { name = "GITEA_URL", value = "http://gitea.agentops.local:3000" },
      { name = "GITEA_OWNER", value = var.gitea_admin_user },
      { name = "GITEA_REPO", value = var.gitea_repo },
    ]
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        awslogs-group         = aws_cloudwatch_log_group.platform.name
        awslogs-region        = var.region
        awslogs-stream-prefix = "reconciler"
      }
    }
  }])
}

resource "aws_scheduler_schedule" "reconcile" {
  name                = "${var.name}-reconcile"
  schedule_expression = "rate(1 minute)"
  state               = var.reconcile_enabled ? "ENABLED" : "DISABLED"

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = aws_ecs_cluster.this.arn
    role_arn = aws_iam_role.scheduler.arn

    ecs_parameters {
      task_definition_arn = aws_ecs_task_definition.reconciler.arn_without_revision
      launch_type         = "FARGATE"
      task_count          = 1
      network_configuration {
        subnets          = module.vpc.private_subnets
        security_groups  = [aws_security_group.app.id]
        assign_public_ip = false
      }
    }

    retry_policy {
      maximum_retry_attempts = 0 # 다음 주기에 어차피 다시 돈다
    }
  }
}
