# EKS Auto Mode: 노드/스토리지/로드밸런서/Pod Identity Agent 를 AWS 가 관리한다.
# 워크샵의 초점은 "운영 에이전트 + GitOps" 이므로 데이터 플레인 관리를 최소화한다.
module "eks" {
  source  = "terraform-aws-modules/eks/aws"
  version = "~> 21.0"

  name               = var.name
  kubernetes_version = var.kubernetes_version

  endpoint_public_access                   = true
  enable_cluster_creator_admin_permissions = true

  compute_config = {
    enabled    = true
    node_pools = ["general-purpose", "system"]
  }

  vpc_id     = module.vpc.vpc_id
  subnet_ids = module.vpc.private_subnets
}
