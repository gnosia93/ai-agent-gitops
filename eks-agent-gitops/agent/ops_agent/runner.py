"""조사 세션 하나를 실행한다: incident 설명 → (도구 호출 루프) → PR / 이슈 / 조치 없음."""

from __future__ import annotations

import contextlib
import hashlib
import time
from dataclasses import dataclass

from anthropic import BetaFallbackState

from . import audit, aws_tools, gitea_tools, k8s_tools
from .config import Config
from .llm import make_client, provider_request_options
from .prompts import SYSTEM_PROMPT


@dataclass
class Result:
    fingerprint: str
    report: str
    outcome_url: str | None
    stop_reason: str | None


def fingerprint_for(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()[:10]


def investigate(cfg: Config, incident: str, fingerprint: str | None = None) -> Result:
    fp = fingerprint or fingerprint_for(f"{incident}|{time.time()}")
    k8s_tools.load_kube()
    git = gitea_tools.Gitea(cfg)
    cs = gitea_tools.ChangeSet(fingerprint=fp)
    tools = k8s_tools.build_tools(cfg) + aws_tools.build_tools(cfg) + gitea_tools.build_tools(cfg, git, cs)

    client = make_client(cfg)
    audit.log("investigation_start", fingerprint=fp, model=cfg.model, dry_run=cfg.dry_run, incident=incident)

    runner = client.beta.messages.tool_runner(
        model=cfg.model,
        max_tokens=16000,
        system=SYSTEM_PROMPT,
        tools=tools,
        messages=[{"role": "user", "content": incident}],
        output_config={"effort": cfg.effort},
        cache_control={"type": "ephemeral"},  # system + tools + 누적 대화를 캐시
        max_iterations=cfg.max_iterations,
        thread=False,
        **provider_request_options(cfg),
    )

    # Bedrock 의 client-side fallback 은 대화 단위 state 로 모델을 고정한다 (대화 하나에 state 하나).
    state_ctx = BetaFallbackState() if cfg.provider == "bedrock" and cfg.fallback_model else contextlib.nullcontext()
    last = None
    try:
        with state_ctx:
            for message in runner:
                last = message
                calls = [b for b in message.content if b.type == "tool_use"]
                audit.log(
                    "turn",
                    model=message.model,
                    stop_reason=message.stop_reason,
                    tools=[{"name": c.name, "input": audit.clip(str(c.input), 400)} for c in calls],
                    usage={
                        "in": message.usage.input_tokens,
                        "out": message.usage.output_tokens,
                        "cache_read": message.usage.cache_read_input_tokens,
                    },
                )
    finally:
        runner.close()

    stop = last.stop_reason if last else None
    report = "\n".join(b.text for b in (last.content if last else []) if b.type == "text").strip()
    if stop == "refusal":
        report = f"[refusal] 모델이 요청을 거절했습니다: {last.stop_details}"
    elif stop == "tool_use":
        report = f"[중단] 최대 반복 횟수({cfg.max_iterations})에 도달했습니다.\n{report}"
    elif stop == "max_tokens":
        report = f"[중단] 응답이 max_tokens 에서 잘렸습니다.\n{report}"

    audit.log("investigation_end", fingerprint=fp, stop_reason=stop, outcome=cs.result_url, report=report)
    return Result(fingerprint=fp, report=report, outcome_url=cs.result_url, stop_reason=stop)
