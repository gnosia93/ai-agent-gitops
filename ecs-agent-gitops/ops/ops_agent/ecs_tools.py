"""ECS / CloudWatch / ELB / ECR 조회 도구 (read-only).

이 모듈에는 Create/Update/Delete 계열 호출이 없다. Task Role 에도 Describe/List/Get 권한만 있으므로
코드가 바뀌어도 쓰기는 IAM 에서 거부된다 (이중 방어).
"""

from __future__ import annotations

import datetime as dt
import json
import os

import boto3
from anthropic import beta_tool
from anthropic.lib.tools import ToolError
from botocore.exceptions import ClientError

from . import audit
from .config import Config

LOG_GROUP = os.getenv("APP_LOG_GROUP", "/agentops-ecs/services")


def _ago(t) -> str:
    if not t:
        return "-"
    s = int((dt.datetime.now(dt.timezone.utc) - t).total_seconds())
    return f"{s // 3600}h{s % 3600 // 60}m ago" if s >= 3600 else f"{s // 60}m{s % 60}s ago"


def _tags(svc: dict) -> dict:
    return {t["key"]: t["value"] for t in svc.get("tags", [])}


def _short(arn: str) -> str:
    return arn.rsplit("/", 1)[-1]


class Aws:
    def __init__(self, cfg: Config):
        r = cfg.aws_region
        self.cfg = cfg
        self.ecs = boto3.client("ecs", region_name=r)
        self.logs = boto3.client("logs", region_name=r)
        self.elb = boto3.client("elbv2", region_name=r)
        self.cw = boto3.client("cloudwatch", region_name=r)
        self.ecr = boto3.client("ecr", region_name=r)

    def services(self) -> list[dict]:
        arns = [a for p in self.ecs.get_paginator("list_services").paginate(cluster=self.cfg.cluster) for a in p["serviceArns"]]
        out = []
        for i in range(0, len(arns), 10):
            out += self.ecs.describe_services(cluster=self.cfg.cluster, services=arns[i : i + 10], include=["TAGS"])["services"]
        return out

    def service(self, name: str) -> dict:
        r = self.ecs.describe_services(cluster=self.cfg.cluster, services=[name], include=["TAGS"])["services"]
        if not r or r[0]["status"] == "INACTIVE":
            raise ToolError(f"서비스 {name} 없음")
        return r[0]

    def stopped_tasks(self, service: str, limit: int = 10) -> list[dict]:
        arns = self.ecs.list_tasks(cluster=self.cfg.cluster, serviceName=service, desiredStatus="STOPPED", maxResults=100)["taskArns"]
        if not arns:
            return []
        tasks = []
        for i in range(0, len(arns), 100):
            tasks += self.ecs.describe_tasks(cluster=self.cfg.cluster, tasks=arns[i : i + 100])["tasks"]
        tasks.sort(key=lambda t: t.get("stoppedAt") or t.get("createdAt"), reverse=True)
        return tasks[:limit]


def build_tools(cfg: Config) -> list:
    aws = Aws(cfg)

    @beta_tool
    def list_services() -> str:
        """클러스터의 서비스 목록: desired/running/pending, 진행 중 배포의 rolloutState, GitOps 태그(배포된 Git revision, reconciler 상태). 조사는 보통 여기서 시작한다."""
        rows = []
        for s in aws.services():
            t = _tags(s)
            primary = next((d for d in s["deployments"] if d["status"] == "PRIMARY"), {})
            rows.append(
                {
                    "name": s["serviceName"],
                    "desired": s["desiredCount"],
                    "running": s["runningCount"],
                    "pending": s["pendingCount"],
                    "taskDefinition": _short(s["taskDefinition"]),
                    "primaryRollout": primary.get("rolloutState"),
                    "deployments": len(s["deployments"]),
                    "gitops": {k: v for k, v in t.items() if k.startswith("gitops.")},
                }
            )
        return json.dumps(rows, ensure_ascii=False, indent=1)

    @beta_tool
    def describe_service(service: str) -> str:
        """서비스 상세: 배포(deployment)별 상태·Task Definition revision·실패 태스크 수·rolloutStateReason, 최근 서비스 이벤트 20개, GitOps 태그.
        circuit breaker 롤백, 헬스체크 실패, 배치 실패 같은 메시지가 이벤트에 나온다.

        Args:
            service: 서비스 이름. 예: orders
        """
        s = aws.service(service)
        out = {
            "desired": s["desiredCount"],
            "running": s["runningCount"],
            "taskDefinition": _short(s["taskDefinition"]),
            "deploymentConfiguration": s.get("deploymentConfiguration"),
            "deployments": [
                {
                    "id": d["id"],
                    "status": d["status"],
                    "taskDefinition": _short(d["taskDefinition"]),
                    "desired": d["desiredCount"],
                    "running": d["runningCount"],
                    "failedTasks": d.get("failedTasks"),
                    "rolloutState": d.get("rolloutState"),
                    "rolloutStateReason": d.get("rolloutStateReason"),
                    "created": _ago(d.get("createdAt")),
                }
                for d in s["deployments"]
            ],
            "events": [f"[{_ago(e['createdAt'])}] {e['message']}" for e in s.get("events", [])[:20]],
            "gitops": {k: v for k, v in _tags(s).items() if k.startswith("gitops.")},
        }
        return audit.clip(json.dumps(out, ensure_ascii=False, indent=1, default=str))

    @beta_tool
    def get_task_definition(task_definition: str) -> str:
        """Task Definition 내용: 이미지, cpu/memory, 환경 변수, secret 이름(값은 보이지 않음), 포트, 읽기 전용 루트 FS.
        revision 두 개를 비교해 무엇이 바뀌었는지 볼 때도 쓴다.

        Args:
            task_definition: family:revision 또는 ARN. 예: agentops-ecs-orders:7
        """
        td = aws.ecs.describe_task_definition(taskDefinition=task_definition)["taskDefinition"]
        c = td["containerDefinitions"][0]
        out = {
            "family": td["family"],
            "revision": td["revision"],
            "cpu": td.get("cpu"),
            "memory": td.get("memory"),
            "image": c["image"],
            "environment": {e["name"]: e["value"] for e in c.get("environment", [])},
            "secrets": [s["name"] for s in c.get("secrets", [])],
            "ports": [p["containerPort"] for p in c.get("portMappings", [])],
            "readonlyRootFilesystem": c.get("readonlyRootFilesystem"),
            "command": c.get("command"),
            "registeredAt": str(td.get("registeredAt")),
        }
        return json.dumps(out, ensure_ascii=False, indent=1)

    @beta_tool
    def list_stopped_tasks(service: str, limit: int = 8) -> str:
        """최근 중지된 태스크: stopCode, stoppedReason, 컨테이너 exit code 와 사유(OutOfMemory, CannotPullContainerError 등), 사용한 Task Definition revision.
        태스크가 계속 죽는 이유를 볼 때 가장 먼저 본다. (ECS 는 중지된 태스크를 약 1시간 보관)

        Args:
            service: 서비스 이름.
            limit: 개수 (최대 20).
        """
        rows = []
        for t in aws.stopped_tasks(service, min(limit, 20)):
            rows.append(
                {
                    "task": _short(t["taskArn"]),
                    "taskDefinition": _short(t["taskDefinitionArn"]),
                    "stopCode": t.get("stopCode"),
                    "stoppedReason": t.get("stoppedReason"),
                    "containers": [
                        {"name": c["name"], "exitCode": c.get("exitCode"), "reason": c.get("reason")} for c in t.get("containers", [])
                    ],
                    "started": _ago(t.get("startedAt")),
                    "stopped": _ago(t.get("stoppedAt")),
                }
            )
        return audit.clip(json.dumps(rows, ensure_ascii=False, indent=1)) if rows else "중지된 태스크 없음"

    @beta_tool
    def get_container_logs(service: str, task_id: str = "", minutes: int = 30, limit: int = 120) -> str:
        """CloudWatch Logs 의 컨테이너 로그 마지막 N줄. task_id 를 주면 그 태스크의 로그만 본다 (list_stopped_tasks 의 task 값).

        Args:
            service: 서비스(=컨테이너) 이름.
            task_id: 선택. 태스크 ID.
            minutes: 최근 몇 분 (최대 180).
            limit: 마지막 몇 줄 (최대 300).
        """
        prefix = f"{service}/{service}/{task_id}" if task_id else f"{service}/{service}/"
        start = int((dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=min(minutes, 180))).timestamp() * 1000)
        events = []
        try:
            for page in aws.logs.get_paginator("filter_log_events").paginate(
                logGroupName=LOG_GROUP, logStreamNamePrefix=prefix, startTime=start, PaginationConfig={"MaxItems": 3000}
            ):
                events += page["events"]
        except ClientError as e:
            raise ToolError(f"로그 조회 실패: {e.response['Error']['Message']}")
        events.sort(key=lambda e: e["timestamp"])
        lines = [
            f"{dt.datetime.fromtimestamp(e['timestamp'] / 1000, dt.timezone.utc):%H:%M:%S} {e['logStreamName'].rsplit('/', 1)[-1][:8]} {e['message'].rstrip()}"
            for e in events[-min(limit, 300) :]
        ]
        return audit.clip("\n".join(lines)) if lines else f"로그 없음 (group={LOG_GROUP}, prefix={prefix})"

    @beta_tool
    def get_target_health(service: str) -> str:
        """서비스에 연결된 ALB Target Group 의 헬스체크 설정(경로, 성공 코드)과 타깃별 상태·실패 사유.

        Args:
            service: 서비스 이름.
        """
        s = aws.service(service)
        out = []
        for lb in s.get("loadBalancers", []):
            tg_arn = lb["targetGroupArn"]
            tg = aws.elb.describe_target_groups(TargetGroupArns=[tg_arn])["TargetGroups"][0]
            th = aws.elb.describe_target_health(TargetGroupArn=tg_arn)["TargetHealthDescriptions"]
            out.append(
                {
                    "targetGroup": tg["TargetGroupName"],
                    "healthCheck": {"path": tg.get("HealthCheckPath"), "matcher": tg.get("Matcher"), "port": tg.get("HealthCheckPort")},
                    "targets": [
                        {
                            "id": t["Target"]["Id"],
                            "state": t["TargetHealth"]["State"],
                            "reason": t["TargetHealth"].get("Reason"),
                            "description": t["TargetHealth"].get("Description"),
                        }
                        for t in th
                    ],
                }
            )
        return json.dumps(out, ensure_ascii=False, indent=1) if out else "로드밸런서 연결 없음"

    @beta_tool
    def get_service_metrics(service: str, minutes: int = 30) -> str:
        """서비스의 CPU / 메모리 사용률(%) 1분 단위 최대값. 메모리 부족이나 과부하 여부를 볼 때 쓴다.

        Args:
            service: 서비스 이름.
            minutes: 최근 몇 분 (최대 180).
        """
        end = dt.datetime.now(dt.timezone.utc)
        dims = [{"Name": "ClusterName", "Value": cfg.cluster}, {"Name": "ServiceName", "Value": service}]
        q = [
            {"Id": m.lower(), "MetricStat": {"Metric": {"Namespace": "AWS/ECS", "MetricName": m, "Dimensions": dims}, "Period": 60, "Stat": "Maximum"}}
            for m in ("CPUUtilization", "MemoryUtilization")
        ]
        r = aws.cw.get_metric_data(MetricDataQueries=q, StartTime=end - dt.timedelta(minutes=min(minutes, 180)), EndTime=end)
        out = {}
        for m in r["MetricDataResults"]:
            pts = sorted(zip(m["Timestamps"], m["Values"]))
            out[m["Id"]] = [f"{t:%H:%M} {v:.0f}%" for t, v in pts[-15:]]
        return json.dumps(out, ensure_ascii=False, indent=1)

    @beta_tool
    def list_image_tags(repository: str = "agentops-ecs/orders", limit: int = 10) -> str:
        """ECR 저장소에 실제로 존재하는 이미지 태그를 최근 push 순으로 본다. 이미지 태그를 바꾸는 수정을 제안하기 전에 반드시 확인한다.

        Args:
            repository: 저장소 이름 또는 이미지 전체 이름.
            limit: 개수 (최대 50).
        """
        repo = repository.split(".amazonaws.com/")[-1].split(":")[0]
        try:
            imgs = [
                d
                for p in aws.ecr.get_paginator("describe_images").paginate(repositoryName=repo, filter={"tagStatus": "TAGGED"})
                for d in p["imageDetails"]
            ]
        except ClientError as e:
            raise ToolError(f"ECR 조회 실패: {e.response['Error']['Message']}")
        imgs.sort(key=lambda d: d["imagePushedAt"], reverse=True)
        return json.dumps(
            {"repository": repo, "images": [{"tags": d.get("imageTags", []), "pushedAt": d["imagePushedAt"].isoformat()} for d in imgs[: min(limit, 50)]]},
            ensure_ascii=False,
            indent=1,
        )

    @beta_tool
    def get_gitops_status(service: str) -> str:
        """reconciler 관점의 상태: Git(main)의 desired state 와 ECS live 상태의 차이, reconciler 가 다음에 할 행동
        (noop / update / blocked = 이 spec 이 배포에 실패해 새 커밋을 기다리는 중 / progressing).

        Args:
            service: 서비스 이름.
        """
        from reconciler.engine import Reconciler
        from reconciler.source import GitSource

        rev, specs = GitSource(url=cfg.git_url, owner=cfg.git_owner, repo=cfg.git_repo).load_specs()
        if service not in specs:
            raise ToolError(f"Git 에 deploy/{service}/service.yaml 없음")
        plan, _, svc = Reconciler(cfg.aws_region, cfg.cluster).plan_one(specs[service], rev)
        return json.dumps(
            {
                "gitHead": rev[:12],
                "liveTags": {k: v for k, v in _tags(svc or {}).items() if k.startswith("gitops.")},
                "plan": {"action": plan.action, "reason": plan.reason, "changes_live_to_git": plan.changes},
            },
            ensure_ascii=False,
            indent=1,
        )

    return [
        list_services,
        describe_service,
        get_task_definition,
        list_stopped_tasks,
        get_container_logs,
        get_target_health,
        get_service_metrics,
        list_image_tags,
        get_gitops_status,
    ]
