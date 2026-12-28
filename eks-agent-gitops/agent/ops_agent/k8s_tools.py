"""Kubernetes / Argo CD 조회 도구 (read-only).

이 모듈에는 create/patch/delete 호출이 없다. 클러스터 쪽 권한도
gitops/platform/ops-agent/rbac.yaml 의 read-only ClusterRole 로 제한되어 있어
설령 코드가 바뀌어도 쓰기는 API 서버에서 거부된다 (이중 방어).
"""

from __future__ import annotations

import datetime as dt
import json

import yaml
from anthropic import beta_tool
from anthropic.lib.tools import ToolError
from kubernetes import client, config
from kubernetes.client.rest import ApiException
from kubernetes.dynamic import DynamicClient

from . import audit
from .config import Config

# get_resource 가 허용하는 kind -> apiVersion. Secret 은 의도적으로 없다.
READABLE_KINDS = {
    "Deployment": "apps/v1",
    "ReplicaSet": "apps/v1",
    "StatefulSet": "apps/v1",
    "DaemonSet": "apps/v1",
    "Pod": "v1",
    "Service": "v1",
    "Endpoints": "v1",
    "ConfigMap": "v1",
    "HorizontalPodAutoscaler": "autoscaling/v2",
    "PodDisruptionBudget": "policy/v1",
    "Ingress": "networking.k8s.io/v1",
    "NodePool": "karpenter.sh/v1",
}


def load_kube() -> None:
    try:
        config.load_incluster_config()
    except config.ConfigException:
        config.load_kube_config()


def _age(ts) -> str:
    if not ts:
        return "-"
    secs = int((dt.datetime.now(dt.timezone.utc) - ts).total_seconds())
    return f"{secs // 3600}h{secs % 3600 // 60}m" if secs >= 3600 else f"{secs // 60}m{secs % 60}s"


def _strip(obj: dict) -> dict:
    md = obj.get("metadata", {})
    md.pop("managedFields", None)
    md.get("annotations", {}).pop("kubectl.kubernetes.io/last-applied-configuration", None)
    return obj


def container_summaries(pod) -> list[dict]:
    out = []
    for cs in pod.status.container_statuses or []:
        st, last = cs.state, cs.last_state
        s = {"name": cs.name, "ready": cs.ready, "restarts": cs.restart_count, "image": cs.image}
        if st.waiting:
            s["waiting"] = {"reason": st.waiting.reason, "message": (st.waiting.message or "")[:300]}
        if st.terminated:
            s["terminated"] = {"reason": st.terminated.reason, "exitCode": st.terminated.exit_code}
        if last and last.terminated:
            s["lastTerminated"] = {
                "reason": last.terminated.reason,
                "exitCode": last.terminated.exit_code,
                "finishedAt": str(last.terminated.finished_at),
            }
        out.append(s)
    return out


def get_application(cfg: Config, name: str) -> dict:
    return client.CustomObjectsApi().get_namespaced_custom_object(
        "argoproj.io", "v1alpha1", cfg.argocd_namespace, "applications", name
    )


def list_applications(cfg: Config, selector: str = "") -> list[dict]:
    return client.CustomObjectsApi().list_namespaced_custom_object(
        "argoproj.io", "v1alpha1", cfg.argocd_namespace, "applications", label_selector=selector
    )["items"]


def build_tools(cfg: Config) -> list:
    core = client.CoreV1Api()
    apps = client.AppsV1Api()
    dyn = DynamicClient(client.ApiClient())

    @beta_tool
    def list_argocd_apps() -> str:
        """Argo CD Application 목록과 각 앱의 Sync/Health 상태, 배포된 Git revision 을 본다. 조사는 보통 여기서 시작한다."""
        rows = []
        for a in list_applications(cfg):
            st = a.get("status", {})
            rows.append(
                {
                    "name": a["metadata"]["name"],
                    "path": a["spec"].get("source", {}).get("path"),
                    "destNamespace": a["spec"].get("destination", {}).get("namespace"),
                    "sync": st.get("sync", {}).get("status"),
                    "health": st.get("health", {}).get("status"),
                    "revision": (st.get("sync", {}).get("revision") or "")[:12],
                    "conditions": [c.get("message") for c in st.get("conditions", [])],
                }
            )
        return json.dumps(rows, ensure_ascii=False, indent=1)

    @beta_tool
    def get_argocd_app(name: str) -> str:
        """Argo CD Application 하나의 상세: 리소스별 health, 최근 sync 결과(operationState), 배포 이력.

        Args:
            name: Application 이름. 예: sample-app
        """
        a = get_application(cfg, name)
        st = a.get("status", {})
        op = st.get("operationState", {})
        detail = {
            "sync": st.get("sync"),
            "health": st.get("health"),
            "unhealthyResources": [
                {k: r.get(k) for k in ("kind", "namespace", "name", "status")} | {"health": r.get("health")}
                for r in st.get("resources", [])
                if r.get("health", {}).get("status") not in (None, "Healthy") or r.get("status") != "Synced"
            ],
            "lastOperation": {
                "phase": op.get("phase"),
                "message": op.get("message"),
                "startedAt": op.get("startedAt"),
                "finishedAt": op.get("finishedAt"),
                "initiatedBy": op.get("operation", {}).get("initiatedBy"),
                "revision": op.get("syncResult", {}).get("revision"),
            },
            "history": [
                {"revision": h.get("revision", "")[:12], "deployedAt": h.get("deployedAt")}
                for h in st.get("history", [])[-5:]
            ],
            "conditions": st.get("conditions", []),
        }
        return audit.clip(json.dumps(detail, ensure_ascii=False, indent=1))

    @beta_tool
    def list_pods(namespace: str, label_selector: str = "") -> str:
        """파드 목록과 컨테이너 상태(대기 사유, 재시작 횟수, 직전 종료 사유/exit code)를 본다.

        Args:
            namespace: 네임스페이스.
            label_selector: 선택. 예: app=orders
        """
        pods = core.list_namespaced_pod(namespace, label_selector=label_selector or None).items
        rows = [
            {
                "name": p.metadata.name,
                "phase": p.status.phase,
                "age": _age(p.metadata.creation_timestamp),
                "node": p.spec.node_name,
                "ownerRS": next((o.name for o in p.metadata.owner_references or []), None),
                "containers": container_summaries(p),
                "conditions": [
                    {"type": c.type, "status": c.status, "reason": c.reason}
                    for c in p.status.conditions or []
                    if c.status != "True"
                ],
            }
            for p in pods
        ]
        return audit.clip(json.dumps(rows, ensure_ascii=False, indent=1))

    @beta_tool
    def get_pod_logs(namespace: str, pod: str, container: str = "", previous: bool = False, tail_lines: int = 150) -> str:
        """파드 로그의 마지막 N줄. CrashLoopBackOff 처럼 재시작 중이면 previous=true 로 직전 컨테이너 로그를 본다.

        Args:
            namespace: 네임스페이스.
            pod: 파드 이름.
            container: 컨테이너 이름 (컨테이너가 하나면 생략).
            previous: 직전에 종료된 컨테이너의 로그를 볼지 여부.
            tail_lines: 마지막 몇 줄 (최대 500).
        """
        try:
            text = core.read_namespaced_pod_log(
                pod,
                namespace,
                container=container or None,
                previous=previous,
                tail_lines=min(tail_lines, 500),
            )
        except ApiException as e:
            raise ToolError(f"로그 조회 실패 ({e.status}): {e.body[:300] if e.body else e.reason}")
        return audit.clip(text or "(empty)")

    @beta_tool
    def get_events(namespace: str, involved_object_name: str = "") -> str:
        """네임스페이스의 최근 이벤트(최신 순, 최대 40개). 스케줄링 실패, 이미지 pull 실패, probe 실패, OOM 등이 여기 나온다.

        Args:
            namespace: 네임스페이스.
            involved_object_name: 선택. 특정 오브젝트(파드/디플로이먼트 이름) 관련 이벤트만.
        """
        fs = f"involvedObject.name={involved_object_name}" if involved_object_name else None
        evs = core.list_namespaced_event(namespace, field_selector=fs).items
        evs.sort(key=lambda e: e.last_timestamp or e.event_time or e.metadata.creation_timestamp, reverse=True)
        rows = [
            {
                "age": _age(e.last_timestamp or e.event_time or e.metadata.creation_timestamp),
                "type": e.type,
                "reason": e.reason,
                "object": f"{e.involved_object.kind}/{e.involved_object.name}",
                "count": e.count,
                "message": (e.message or "")[:300],
            }
            for e in evs[:40]
        ]
        return audit.clip(json.dumps(rows, ensure_ascii=False, indent=1))

    @beta_tool
    def get_rollout_status(namespace: str, deployment: str) -> str:
        """Deployment 의 롤아웃 상태: replicas, conditions(Progressing/Available), ReplicaSet 별 revision·이미지·replica 수.

        Args:
            namespace: 네임스페이스.
            deployment: Deployment 이름.
        """
        d = apps.read_namespaced_deployment(deployment, namespace)
        sel = ",".join(f"{k}={v}" for k, v in (d.spec.selector.match_labels or {}).items())
        rss = apps.list_namespaced_replica_set(namespace, label_selector=sel).items
        out = {
            "generation": d.metadata.generation,
            "observedGeneration": d.status.observed_generation,
            "replicas": {
                "desired": d.spec.replicas,
                "updated": d.status.updated_replicas,
                "ready": d.status.ready_replicas,
                "available": d.status.available_replicas,
                "unavailable": d.status.unavailable_replicas,
            },
            "conditions": [
                {"type": c.type, "status": c.status, "reason": c.reason, "message": c.message}
                for c in d.status.conditions or []
            ],
            "replicaSets": sorted(
                [
                    {
                        "name": rs.metadata.name,
                        "revision": (rs.metadata.annotations or {}).get("deployment.kubernetes.io/revision"),
                        "images": [c.image for c in rs.spec.template.spec.containers],
                        "replicas": rs.status.replicas,
                        "ready": rs.status.ready_replicas,
                        "age": _age(rs.metadata.creation_timestamp),
                    }
                    for rs in rss
                ],
                key=lambda r: int(r["revision"] or 0),
                reverse=True,
            )[:5],
        }
        return json.dumps(out, ensure_ascii=False, indent=1, default=str)

    @beta_tool
    def get_resource(kind: str, namespace: str, name: str) -> str:
        """클러스터에 실제로 적용된(live) 리소스를 YAML 로 본다. Git 의 매니페스트와 비교해 drift 를 확인할 때 쓴다.
        Secret 은 읽을 수 없다.

        Args:
            kind: 허용: Deployment, ReplicaSet, StatefulSet, DaemonSet, Pod, Service, Endpoints, ConfigMap, HorizontalPodAutoscaler, PodDisruptionBudget, Ingress, NodePool
            namespace: 네임스페이스 (클러스터 범위 리소스면 빈 문자열).
            name: 리소스 이름.
        """
        if kind not in READABLE_KINDS:
            raise ToolError(f"{kind} 는 조회할 수 없습니다. 허용: {', '.join(READABLE_KINDS)}")
        res = dyn.resources.get(api_version=READABLE_KINDS[kind], kind=kind)
        obj = res.get(name=name, namespace=namespace or None).to_dict()
        return audit.clip(yaml.safe_dump(_strip(obj), sort_keys=False, allow_unicode=True))

    @beta_tool
    def get_nodes_summary() -> str:
        """노드 수, 노드별 allocatable CPU/메모리, NotReady·압박(Pressure) 상태. 스케줄링 실패(Pending)가 용량 문제인지 볼 때 쓴다."""
        rows = []
        for n in core.list_node().items:
            bad = [c.type for c in n.status.conditions or [] if (c.type == "Ready") != (c.status == "True")]
            rows.append(
                {
                    "name": n.metadata.name,
                    "nodepool": (n.metadata.labels or {}).get("karpenter.sh/nodepool"),
                    "instanceType": (n.metadata.labels or {}).get("node.kubernetes.io/instance-type"),
                    "allocatable": {"cpu": n.status.allocatable.get("cpu"), "memory": n.status.allocatable.get("memory")},
                    "problems": bad,
                    "age": _age(n.metadata.creation_timestamp),
                }
            )
        return json.dumps(rows, ensure_ascii=False, indent=1)

    return [
        list_argocd_apps,
        get_argocd_app,
        list_pods,
        get_pod_logs,
        get_events,
        get_rollout_status,
        get_resource,
        get_nodes_summary,
    ]
