"""LLM 없이 규칙으로 이상 징후를 찾는다. watch 모드는 여기서 찾은 것만 에이전트에게 넘긴다."""

from __future__ import annotations

import datetime as dt
import hashlib
from dataclasses import dataclass

from .config import Config
from .ecs_tools import Aws, _tags

WINDOW = dt.timedelta(minutes=15)
SELF = "ops-agent"


@dataclass
class Incident:
    service: str
    revision: str
    signals: list[str]

    @property
    def fingerprint(self) -> str:
        # 같은 서비스·같은 Git revision 이면 같은 fingerprint → 중복 조사/PR 방지.
        # 증상 종류는 넣지 않는다: 하나의 장애가 시간에 따라 신호가 늘어나기 때문.
        return hashlib.sha1(f"{self.service}|{self.revision}".encode()).hexdigest()[:10]

    def to_prompt(self) -> str:
        sig = "\n".join(f"- {s}" for s in self.signals)
        return (
            f"[자동 감지] ECS 서비스 `{self.service}` (gitops.revision `{self.revision}`) 에서 다음 이상 신호가 감지되었습니다.\n"
            f"{sig}\n\n원인을 조사하고 필요한 조치를 하세요."
        )


def classify(task: dict) -> str | None:
    reason = task.get("stoppedReason") or ""
    creasons = " ".join(c.get("reason") or "" for c in task.get("containers", []))
    exits = [c.get("exitCode") for c in task.get("containers", []) if c.get("exitCode") is not None]
    if "OutOfMemory" in creasons:
        return "OOM"
    if "CannotPullContainerError" in reason + creasons:
        return "ImagePull"
    if "ELB health checks" in reason:
        return "ELBHealthCheck"
    if task.get("stopCode") == "TaskFailedToStart":
        return "FailedToStart"
    if task.get("stopCode") == "EssentialContainerExited" and any(e != 0 for e in exits):
        return "Crash"
    if 137 in exits:
        # SIGKILL. Fargate 에서 태스크 메모리를 넘으면 OutOfMemoryError 사유 없이 137 로만 남는 경우가 있다
        return "Killed137"
    return None


def detect(cfg: Config) -> list[Incident]:
    aws = Aws(cfg)
    now = dt.datetime.now(dt.timezone.utc)
    out = []
    for s in aws.services():
        name = s["serviceName"]
        tags = _tags(s)
        if name == SELF or tags.get("managed-by") != "gitops":
            continue
        signals = []
        if tags.get("gitops.status") == "Failed":
            signals.append("GitOpsFailed: reconciler 가 이 spec 의 배포 실패(롤백)를 기록하고 새 커밋을 기다리는 중")
        for d in s["deployments"]:
            if d.get("rolloutState") == "FAILED":
                signals.append(f"RolloutFailed: {d.get('rolloutStateReason', '')[:200]}")
        healthy = (
            tags.get("gitops.status") == "Synced"
            and s["runningCount"] >= s["desiredCount"]
            and all(d.get("rolloutState") == "COMPLETED" for d in s["deployments"])
        )
        kinds: dict[str, int] = {}
        # 서비스가 정상이면 과거(이미 복구된 장애)의 중지 기록은 신호로 쓰지 않는다
        for t in [] if healthy else aws.stopped_tasks(name, 20):
            if t.get("stoppedAt") and now - t["stoppedAt"] < WINDOW:
                k = classify(t)
                if k:
                    kinds[k] = kinds.get(k, 0) + 1
        for k, n in kinds.items():
            if n >= 2:
                signals.append(f"{k}: 최근 15분 동안 {n}개 태스크 중지")
        if signals:
            out.append(Incident(service=name, revision=tags.get("gitops.revision", "?"), signals=signals))
    return out
