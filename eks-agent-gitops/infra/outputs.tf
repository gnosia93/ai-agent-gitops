output "cluster_name" {
  value = module.eks.cluster_name
}

output "region" {
  value = var.region
}

output "ecr_registry" {
  value = split("/", aws_ecr_repository.this["sample-app"].repository_url)[0]
}

output "ecr_repositories" {
  value = { for k, r in aws_ecr_repository.this : k => r.repository_url }
}

output "agent_role_arn" {
  value = aws_iam_role.agent.arn
}

output "kubeconfig_command" {
  value = "aws eks update-kubeconfig --name ${module.eks.cluster_name} --region ${var.region}"
}

output "gitea_admin_user" {
  value = var.gitea_admin_user
}

output "gitea_admin_password" {
  value     = random_password.gitea_admin.result
  sensitive = true
}

output "gitea_internal_url" {
  description = "클러스터 내부(Argo CD, 에이전트)에서 쓰는 Gitea 주소"
  value       = "http://gitea-http.gitea.svc.cluster.local:3000"
}
