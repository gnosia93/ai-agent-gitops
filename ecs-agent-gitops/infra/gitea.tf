# VPC 안에서 돌아가는 self-hosted Git 서버 (Gitea on Fargate + EFS).
# reconciler 와 운영 에이전트는 Cloud Map 이름 gitea.agentops.local:3000 으로 접근하고,
# 사람은 ECS Exec 기반 SSM 포트 포워딩(scripts/gitea-tunnel.sh)으로 접근한다. 인터넷에 노출하지 않는다.

resource "random_password" "gitea_admin" {
  length  = 20
  special = false
}

resource "aws_secretsmanager_secret" "gitea_admin" {
  name                    = "${var.name}/gitea-admin-password"
  recovery_window_in_days = 0
}

resource "aws_secretsmanager_secret_version" "gitea_admin" {
  secret_id     = aws_secretsmanager_secret.gitea_admin.id
  secret_string = random_password.gitea_admin.result
}

# 에이전트용 Gitea 토큰. 값은 Module 01 에서 bootstrap 후 CLI 로 넣는다 (Terraform state 에 남기지 않음)
resource "aws_secretsmanager_secret" "gitea_agent_token" {
  name                    = "${var.name}/gitea-agent-token"
  recovery_window_in_days = 0
}

resource "aws_efs_file_system" "gitea" {
  encrypted = true
  tags      = { Name = "${var.name}-gitea" }
}

resource "aws_efs_mount_target" "gitea" {
  count           = length(local.azs) # subnet ID 는 apply 전에 알 수 없으므로 for_each 대신 AZ 개수로
  file_system_id  = aws_efs_file_system.gitea.id
  subnet_id       = module.vpc.private_subnets[count.index]
  security_groups = [aws_security_group.efs.id]
}

resource "aws_efs_access_point" "gitea" {
  file_system_id = aws_efs_file_system.gitea.id
  posix_user {
    uid = 1000 # rootless 이미지의 git 사용자
    gid = 1000
  }
  root_directory {
    path = "/gitea"
    creation_info {
      owner_uid   = 1000
      owner_gid   = 1000
      permissions = "755"
    }
  }
}

resource "aws_service_discovery_service" "gitea" {
  name = "gitea"
  dns_config {
    namespace_id = aws_service_discovery_private_dns_namespace.this.id
    dns_records {
      type = "A"
      ttl  = 10
    }
    routing_policy = "MULTIVALUE"
  }
}

locals {
  # 서버가 뜬 뒤 관리자 계정을 한 번 만든다 (이미 있으면 무시). 이후 원래 entrypoint 로 Gitea 실행.
  gitea_bootstrap = <<-EOT
    (for i in $(seq 1 90); do sleep 2; gitea -c "$GITEA_APP_INI" admin user list >/dev/null 2>&1 && break; done
     gitea -c "$GITEA_APP_INI" admin user create --admin --username "$ADMIN_USER" --password "$ADMIN_PASSWORD" \
       --email "$ADMIN_USER@agentops.local" --must-change-password=false 2>&1 | grep -v "already exists" || true) &
    exec /usr/local/bin/docker-entrypoint.sh
  EOT
}

resource "aws_ecs_task_definition" "gitea" {
  family                   = "${var.name}-gitea"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = 512
  memory                   = 1024
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.gitea.arn

  volume {
    name = "data"
    efs_volume_configuration {
      file_system_id     = aws_efs_file_system.gitea.id
      transit_encryption = "ENABLED"
      authorization_config {
        access_point_id = aws_efs_access_point.gitea.id
        iam             = "ENABLED"
      }
    }
  }

  container_definitions = jsonencode([{
    name         = "gitea"
    image        = var.gitea_image
    essential    = true
    entryPoint   = ["/usr/bin/dumb-init", "--", "sh", "-c"]
    command      = [local.gitea_bootstrap]
    portMappings = [{ containerPort = 3000, protocol = "tcp" }]
    mountPoints  = [{ sourceVolume = "data", containerPath = "/var/lib/gitea" }]
    environment = [
      { name = "GITEA_APP_INI", value = "/var/lib/gitea/custom/conf/app.ini" }, # 설정도 EFS 에 영속화
      { name = "GITEA__database__DB_TYPE", value = "sqlite3" },
      { name = "GITEA__security__INSTALL_LOCK", value = "true" },
      { name = "GITEA__service__DISABLE_REGISTRATION", value = "true" },
      { name = "GITEA__server__ROOT_URL", value = "http://gitea.agentops.local:3000/" },
      { name = "GITEA__repository__DEFAULT_BRANCH", value = "main" },
      { name = "GITEA__actions__ENABLED", value = "false" },
      { name = "ADMIN_USER", value = var.gitea_admin_user },
    ]
    secrets = [{ name = "ADMIN_PASSWORD", valueFrom = aws_secretsmanager_secret.gitea_admin.arn }]
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        awslogs-group         = aws_cloudwatch_log_group.platform.name
        awslogs-region        = var.region
        awslogs-stream-prefix = "gitea"
      }
    }
  }])
}

resource "aws_ecs_service" "gitea" {
  name                   = "gitea"
  cluster                = aws_ecs_cluster.this.id
  task_definition        = aws_ecs_task_definition.gitea.arn
  desired_count          = 1
  launch_type            = "FARGATE"
  enable_execute_command = true # SSM 포트 포워딩용

  # sqlite 를 EFS 에 두므로 동시에 두 태스크가 뜨지 않게 한다
  deployment_minimum_healthy_percent = 0
  deployment_maximum_percent         = 100

  network_configuration {
    subnets         = module.vpc.private_subnets
    security_groups = [aws_security_group.gitea.id]
  }

  service_registries {
    registry_arn = aws_service_discovery_service.gitea.arn
  }

  depends_on = [aws_efs_mount_target.gitea]
}
