# 클러스터 안에서 돌아가는 self-hosted Git 서버 (Gitea).
# Argo CD 는 클러스터 내부 주소로 이 저장소를 pull 하고, 운영 에이전트는 Gitea API 로 PR 을 연다.
# 외부 Git 서비스 계정이나 토큰 없이 워크샵 전체가 AWS 안에서 끝난다.

# EKS Auto Mode 는 기본 StorageClass 를 만들지 않는다. Gitea 데이터용 EBS gp3 StorageClass.
resource "kubernetes_storage_class_v1" "ebs" {
  metadata {
    name = "auto-ebs-sc"
    annotations = {
      "storageclass.kubernetes.io/is-default-class" = "true"
    }
  }
  storage_provisioner    = "ebs.csi.eks.amazonaws.com"
  volume_binding_mode    = "WaitForFirstConsumer"
  reclaim_policy         = "Delete"
  allow_volume_expansion = true
  parameters = {
    type      = "gp3"
    encrypted = "true"
  }

  depends_on = [module.eks]
}

resource "random_password" "gitea_admin" {
  length  = 20
  special = false
}

resource "helm_release" "gitea" {
  name             = "gitea"
  namespace        = "gitea"
  create_namespace = true
  repository       = "https://dl.gitea.com/charts/"
  chart            = "gitea"
  version          = var.gitea_chart_version
  timeout          = 600

  values = [yamlencode({
    # 워크샵용 단일 인스턴스: 외부 DB/캐시 없이 sqlite + 메모리 캐시
    "postgresql-ha"  = { enabled = false }
    postgresql       = { enabled = false }
    "valkey-cluster" = { enabled = false }
    valkey           = { enabled = false }
    test             = { enabled = false }

    strategy = { type = "Recreate" } # RWO 볼륨 하나를 쓰므로 롤링 업데이트 불가

    persistence = {
      enabled      = true
      size         = "5Gi"
      storageClass = kubernetes_storage_class_v1.ebs.metadata[0].name
      # 차트 기본값은 PVC 에 helm.sh/resource-policy: keep 을 붙여 uninstall 후에도 남긴다.
      # 그러면 terraform destroy 뒤 EBS 볼륨이 고아로 남으므로 워크샵에서는 끈다 (null = 키 삭제)
      annotations = { "helm.sh/resource-policy" = null }
    }

    resources = {
      requests = { cpu = "100m", memory = "256Mi" }
      limits   = { memory = "1Gi" }
    }

    gitea = {
      admin = {
        username     = var.gitea_admin_user
        password     = random_password.gitea_admin.result
        email        = "${var.gitea_admin_user}@agentops.local"
        passwordMode = "initialOnlyNoReset"
      }
      config = {
        database = { DB_TYPE = "sqlite3" }
        session  = { PROVIDER = "memory" }
        cache    = { ADAPTER = "memory" }
        queue    = { TYPE = "level" }
        server = {
          ROOT_URL = "http://gitea-http.gitea.svc.cluster.local:3000/"
        }
        service = {
          DISABLE_REGISTRATION = true
        }
        repository = {
          DEFAULT_BRANCH = "main"
        }
        actions = { ENABLED = false }
      }
    }
  })]

  depends_on = [module.eks]
}
