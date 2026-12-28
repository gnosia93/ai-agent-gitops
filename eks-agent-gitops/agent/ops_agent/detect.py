"""LLM 없이 규칙으로 이상 징후를 찾는다. watch 모드는 여기서 찾은 것만 에이전트에게 넘긴다.

모든 이상에 LLM 을 부르지 않는 것이 비용·소음 면에서 중요하다.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from kubernetes import client

from . import k8s_tools
from .config import Config

BAD_WAITING = {"CrashLoopBackOff", "ImagePullBackOff", "ErrImagePull", "CreateContainerConfigError", "CreateContainerError"}


@dataclass
class Incident:
    app: str
    namespace: str
    revision: str
    signals: list[str]

    @property
    def fingerprint(self) -> str:
        # 같은 앱·같은 Git revision 이면 같은 fingerprint → 같은 브랜치 이름 → 중복 조사/PR 방지.
        # 증상 종류는 넣지 않는다: 하나의 장애가 시간에 따라 Degraded → CrashLoopBackOff 처럼 신호가 늘어나기 때문.
        return hashlib.sha1(f"{self.app}|{self.revision}".encode()).hexdigest()[:10]

    def to_prompt(self) -> str:
        sig = "\n".join(f"- {s}" for s in self.signals)
        return (
            f"[자동 감지] Argo CD 앱 `{self.app}` (namespace `{self.namespace}`, revision `{self.revision[:12]}`) "
            f"에서 다음 이상 신호가 감지되었습니다.\n{sig}\n\n원인을 조사하고 필요한 조치를 하세요."
        )


def detect(cfg: Config) -> list[Incident]:
    core = client.CoreV1Api()
    incidents = []
    for app in k8s_tools.list_applications(cfg, cfg.watch_selector):
        name = app["metadata"]["name"]
        ns = app["spec"].get("destination", {}).get("namespace", "default")
        st = app.get("status", {})
        revision = st.get("sync", {}).get("revision") or ""
        signals = []

        health = st.get("health", {}).get("status")
        if health in ("Degraded", "Missing"):
            signals.append(f"ArgoHealth:{health} {st.get('health', {}).get('message', '')}".strip())
        for c in st.get("conditions", []):
            if c.get("type", "").endswith("Error"):
                signals.append(f"ArgoCondition:{c['type']} {c.get('message', '')[:200]}")
        if st.get("operationState", {}).get("phase") in ("Failed", "Error"):
            signals.append(f"ArgoSyncFailed: {st['operationState'].get('message', '')[:200]}")

        for p in core.list_namespaced_pod(ns).items:
            for cs in k8s_tools.container_summaries(p):
                w = cs.get("waiting", {}).get("reason")
                if w in BAD_WAITING:
                    signals.append(f"{w}: pod={p.metadata.name} container={cs['name']} restarts={cs['restarts']}")
                last = cs.get("lastTerminated", {}).get("reason")
                if last == "OOMKilled" and cs["restarts"] >= 2:
                    signals.append(f"OOMKilled: pod={p.metadata.name} container={cs['name']} restarts={cs['restarts']}")

        if signals:
            incidents.append(Incident(app=name, namespace=ns, revision=revision, signals=signals))
    return incidents
