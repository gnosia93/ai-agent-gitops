"""감사 로그: 에이전트가 무엇을 보고 무엇을 했는지 JSON Lines 로 stdout 에 남긴다."""

import json
import sys
import time


def log(event: str, **fields) -> None:
    rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "event": event, **fields}
    print(json.dumps(rec, ensure_ascii=False, default=str), file=sys.stdout, flush=True)


def clip(text: str, limit: int = 12000) -> str:
    """도구 출력이 지나치게 길 때 앞뒤를 남기고 자른다. 잘랐다는 사실을 모델이 알 수 있게 표시한다."""
    if len(text) <= limit:
        return text
    head = text[: limit // 2]
    tail = text[-limit // 2 :]
    return f"{head}\n...[{len(text) - limit} chars truncated]...\n{tail}"
