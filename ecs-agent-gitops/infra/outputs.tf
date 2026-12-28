output "region" {
  value = var.region
}

output "cluster" {
  value = aws_ecs_cluster.this.name
}

output "alb_url" {
  value = "http://${aws_lb.this.dns_name}"
}

output "ecr_registry" {
  value = split("/", aws_ecr_repository.this["orders"].repository_url)[0]
}

output "ecr_repositories" {
  value = { for k, r in aws_ecr_repository.this : k => r.repository_url }
}

output "gitea_admin_user" {
  value = var.gitea_admin_user
}

output "gitea_admin_password" {
  value     = random_password.gitea_admin.result
  sensitive = true
}

output "gitea_agent_token_secret" {
  value = aws_secretsmanager_secret.gitea_agent_token.name
}
