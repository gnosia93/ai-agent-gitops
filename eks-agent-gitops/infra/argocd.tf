resource "helm_release" "argocd" {
  name             = "argocd"
  namespace        = "argocd"
  create_namespace = true
  repository       = "https://argoproj.github.io/argo-helm"
  chart            = "argo-cd"
  version          = var.argocd_chart_version

  values = [yamlencode({
    configs = {
      params = {
        # 워크샵에서는 port-forward 로 UI 접근. TLS 종료는 하지 않는다.
        "server.insecure" = true
      }
      cm = {
        # Git 폴링 주기 (기본 180s). 실습 속도를 위해 60s 로 줄인다.
        "timeout.reconciliation"        = "60s"
        "timeout.reconciliation.jitter" = "0s" # 기본 jitter(최대 60s)를 끄면 병합 후 반영이 최대 1분
      }
    }
  })]

  depends_on = [module.eks]
}
