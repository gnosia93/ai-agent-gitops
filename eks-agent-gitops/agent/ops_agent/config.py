import os
from dataclasses import dataclass, field


def _env(name: str, default: str = ""):
    return field(default_factory=lambda: os.getenv(name, default))


def _bool(name: str, default: bool):
    return field(default_factory=lambda: (os.getenv(name) or str(default)).lower() in ("1", "true", "yes"))


def _int(name: str, default: int):
    return field(default_factory=lambda: int(os.getenv(name, str(default))))


def _default_model() -> str:
    # Bedrock: Claude Opus 5.6 은 30일 데이터 보존이 필요하다. 계정의 Bedrock 데이터 보존 설정이 이를 허용하지 않으면
    # 400 "data retention mode 'default' is not available for this model" 이 나므로 워크샵 기본값은 Opus 5.5.
    # 허용되는 계정이면 AGENT_MODEL=global.anthropic.claude-opus-5-6 으로 바꾼다.
    if os.getenv("AGENT_PROVIDER", "bedrock") == "bedrock":
        return "global.anthropic.claude-opus-5-5"
    return "claude-opus-5-6"


@dataclass(frozen=True)
class Config:
    """모든 값은 환경 변수에서 읽는다 (인스턴스를 만들 때)."""

    # --- Claude ---
    # bedrock: Amazon Bedrock (IAM 인증: instance role / Pod Identity) / anthropic: Claude API
    provider: str = _env("AGENT_PROVIDER", "bedrock")
    aws_region: str = _env("AWS_REGION", "ap-northeast-2")
    model: str = field(default_factory=lambda: os.getenv("AGENT_MODEL") or _default_model())
    # Bedrock 에는 server-side fallback 이 없으므로 SDK middleware 로, 안전 분류기가 요청을 거절(refusal)하면 재시도할 모델.
    # 빈 문자열이면 fallback 을 끈다.
    fallback_model: str = _env("AGENT_FALLBACK_MODEL", "global.anthropic.claude-opus-4-8")
    effort: str = _env("AGENT_EFFORT", "high")
    max_iterations: int = _int("AGENT_MAX_ITERATIONS", 30)

    # --- Gitea (GitOps 저장소) ---
    git_url: str = field(
        default_factory=lambda: os.getenv("GITEA_URL", "http://gitea-http.gitea.svc.cluster.local:3000").rstrip("/")
    )
    git_owner: str = _env("GITEA_OWNER", "workshop")
    git_repo: str = _env("GITEA_REPO", "agentops-eks-gitops")
    git_token: str = field(default_factory=lambda: os.getenv("GITEA_TOKEN", ""), repr=False)
    base_branch: str = _env("GITOPS_BASE_BRANCH", "main")
    # 에이전트가 수정을 제안할 수 있는 경로. 플랫폼(에이전트 자신, Argo Application) 은 제외한다.
    allowed_paths: tuple = field(
        default_factory=lambda: tuple(
            p.strip() for p in os.getenv("AGENT_ALLOWED_PATHS", "gitops/workloads/").split(",") if p.strip()
        )
    )

    # --- Kubernetes / Argo CD ---
    argocd_namespace: str = _env("ARGOCD_NAMESPACE", "argocd")
    watch_selector: str = _env("AGENT_WATCH_SELECTOR", "agent.ops/watch=true")
    watch_interval_s: int = _int("AGENT_WATCH_INTERVAL_S", 60)

    # --- 안전장치 ---
    # dry_run=True 면 PR/Issue 를 만들지 않고 diff 만 출력한다.
    dry_run: bool = _bool("AGENT_DRY_RUN", False)


def load() -> Config:
    return Config()
