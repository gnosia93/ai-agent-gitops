variable "name" {
  description = "리소스 이름 prefix. reconciler 가 SSM /<name>/ 경로를 읽는다"
  type        = string
  default     = "agentops-ecs"
}

variable "region" {
  type    = string
  default = "ap-northeast-2"
}

variable "vpc_cidr" {
  type    = string
  default = "10.50.0.0/16"
}

variable "gitea_image" {
  type    = string
  default = "docker.gitea.com/gitea:1.27-rootless"
}

variable "gitea_admin_user" {
  description = "Gitea 관리자(= 워크샵 참가자, 사람 리뷰어) 계정"
  type        = string
  default     = "workshop"
}

variable "gitea_repo" {
  type    = string
  default = "agentops-ecs-gitops"
}

variable "ops_image_tag" {
  description = "reconciler 가 쓰는 ops 이미지 태그 (Module 01 에서 빌드)"
  type        = string
  default     = "v1"
}

variable "reconcile_enabled" {
  description = "reconciler 스케줄 활성화. 이미지를 push 하기 전에는 false 로 둔다"
  type        = bool
  default     = false
}
