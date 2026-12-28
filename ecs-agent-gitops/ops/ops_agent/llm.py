import anthropic
from anthropic import BetaRefusalFallbackMiddleware

from .config import Config


def make_client(cfg: Config):
    """Claude 클라이언트를 만든다.

    - bedrock: AnthropicBedrock (bedrock-runtime). 인증은 AWS 기본 자격 증명 체인
      (EKS Pod Identity / ECS Task Role / 로컬 AWS 프로파일) 을 그대로 쓴다.
      Bedrock 에는 server-side fallback 이 없으므로 client-side refusal fallback middleware 를 붙인다.
    - anthropic: Claude API. 자격 증명은 SDK 가 알아서 찾는다 (ant auth login 또는 ANTHROPIC_API_KEY).
    """
    if cfg.provider == "bedrock":
        middleware = (
            [BetaRefusalFallbackMiddleware([{"model": cfg.fallback_model}])] if cfg.fallback_model else None
        )
        return anthropic.AnthropicBedrock(aws_region=cfg.aws_region, middleware=middleware)
    if cfg.provider == "anthropic":
        return anthropic.Anthropic()
    raise ValueError(f"unknown AGENT_PROVIDER: {cfg.provider}")


def provider_request_options(cfg: Config) -> dict:
    """provider 별 추가 요청 파라미터."""
    if cfg.provider == "anthropic":
        # Claude API 에서는 server-side fallback 을 켠다: 안전 분류기가 요청을 거절하면 권장 모델로 재시도.
        return {"fallbacks": "default", "betas": ["server-side-fallback-2026-07-01"]}
    return {}
