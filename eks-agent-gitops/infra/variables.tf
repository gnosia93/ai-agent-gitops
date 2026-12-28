variable "name" {
  description = "클러스터 및 리소스 이름 prefix"
  type        = string
  default     = "agentops-eks"
}

variable "region" {
  type    = string
  default = "ap-northeast-2"
}

variable "kubernetes_version" {
  description = "EKS Kubernetes 버전. 콘솔에서 지원 버전을 확인한 뒤 필요하면 바꾼다."
  type        = string
  default     = "1.37"
}

variable "vpc_cidr" {
  type    = string
  default = "10.40.0.0/16"
}

variable "argocd_chart_version" {
  description = "argo/argo-cd Helm chart 버전"
  type        = string
  default     = "10.20.14"
}

variable "agent_namespace" {
  type    = string
  default = "ops-agent"
}

variable "agent_service_account" {
  type    = string
  default = "ops-agent"
}

variable "gitea_chart_version" {
  description = "gitea-charts/gitea Helm chart 버전"
  type        = string
  default     = "12.7.0"
}

variable "gitea_admin_user" {
  description = "Gitea 관리자(= 워크샵 참가자, 사람 리뷰어) 계정"
  type        = string
  default     = "workshop"
}
