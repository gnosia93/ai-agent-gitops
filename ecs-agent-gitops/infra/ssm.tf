# reconciler 가 service.yaml 의 이름 참조를 실제 값으로 바꿀 때 읽는 플랫폼 값.
# Git(앱 팀)에는 ARN/ID 를 쓰지 않고 이름만 쓴다 → 플랫폼과 앱의 경계.
locals {
  platform_params = {
    "cluster"                   = aws_ecs_cluster.this.name
    "net/subnets"               = join(",", module.vpc.private_subnets)
    "net/app-sg"                = aws_security_group.app.id
    "logs/group"                = aws_cloudwatch_log_group.services.name
    "iam/execution-role"        = aws_iam_role.execution.arn
    "iam/task-role/orders"      = aws_iam_role.orders.arn
    "iam/task-role/ops-agent"   = aws_iam_role.agent.arn
    "alb/tg/orders"             = aws_lb_target_group.orders.arn
    "secrets/gitea-agent-token" = aws_secretsmanager_secret.gitea_agent_token.arn
  }
}

resource "aws_ssm_parameter" "platform" {
  for_each = local.platform_params
  name     = "/${var.name}/${each.key}"
  type     = "String"
  value    = each.value
}
