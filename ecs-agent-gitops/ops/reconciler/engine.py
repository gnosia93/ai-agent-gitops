"""plan / apply."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field

import boto3

from . import render

TAG = "gitops"


def log(event: str, **kw) -> None:
    print(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "event": event, **kw}, ensure_ascii=False, default=str), flush=True)


@dataclass
class Plan:
    service: str
    action: str  # create | update | noop | blocked | progressing
    reason: str
    changes: list[str] = field(default_factory=list)
    revision: str = ""
    spec_hash: str = ""
    td_changed: bool = True  # False 면 desiredCount 등만 다르므로 기존 Task Definition 을 그대로 쓴다


def _tags(svc: dict) -> dict:
    return {t["key"]: t["value"] for t in svc.get("tags", [])}


def _rolled_back_since(svc: dict, since: float) -> bool:
    for e in svc.get("events", [])[:30]:
        if e["createdAt"].timestamp() < since:
            break
        m = e["message"]
        if "deployment failed" in m or "rolling back" in m or "circuit breaker" in m:
            return True
    return False


class Reconciler:
    def __init__(self, region: str, cluster: str | None = None):
        self.region = region
        self.ecs = boto3.client("ecs", region_name=region)
        self.platform = render.load_platform(region)
        self.cluster = cluster or self.platform["cluster"]

    def describe(self, name: str) -> dict | None:
        r = self.ecs.describe_services(cluster=self.cluster, services=[name], include=["TAGS"])
        svcs = [s for s in r["services"] if s["status"] != "INACTIVE"]
        return svcs[0] if svcs else None

    def plan_one(self, spec: dict, revision: str) -> tuple[Plan, dict, dict | None]:
        name = spec["name"]
        td = render.task_definition(spec, self.platform, self.region)
        want = render.normalize_td(td)
        count = int(spec["desiredCount"])
        h = render.spec_hash(want, count)
        svc = self.describe(name)
        p = Plan(service=name, action="noop", reason="in sync", revision=revision, spec_hash=h)
        if svc is None:
            p.action, p.reason = "create", "service not found"
            return p, td, None

        tags = _tags(svc)
        live_td = self.ecs.describe_task_definition(taskDefinition=svc["taskDefinition"])["taskDefinition"]
        p.changes = render.diff(render.normalize_td(live_td), want)
        p.td_changed = bool(p.changes)
        if svc["desiredCount"] != count:
            p.changes.append(f"desiredCount: {svc['desiredCount']} -> {count}")

        in_progress = any(d.get("rolloutState") == "IN_PROGRESS" for d in svc["deployments"])
        applied_same = tags.get(f"{TAG}.spec") == h
        if not p.changes:
            p.action, p.reason = "noop", "in sync"
        elif applied_same and in_progress and p.td_changed:
            # 같은 spec 을 적용했는데 Task Definition 이 다르다 = 롤백 등 ECS 쪽 배포가 진행 중. 끝날 때까지 건드리지 않는다
            # (desiredCount 만 다른 drift 는 기다리지 않고 바로 고친다)
            p.action, p.reason = "progressing", "a deployment is in progress (possibly a rollback)"
        elif applied_same and (
            tags.get(f"{TAG}.status") == "Failed"
            or _rolled_back_since(svc, float(tags.get(f"{TAG}.applied-at", "0")))
        ):
            p.action = "blocked"
            p.reason = "this spec failed to deploy (circuit breaker rollback). waiting for a new commit"
        else:
            p.action = "update"
            p.reason = "drift (live changed outside Git)" if applied_same else "new desired state in Git"
        return p, td, svc

    def apply_one(self, spec: dict, revision: str, dry_run: bool = False) -> Plan:
        p, td, svc = self.plan_one(spec, revision)
        log("plan", **p.__dict__)
        if dry_run or p.action == "noop" and svc is not None and _tags(svc).get(f"{TAG}.status") == "Synced":
            return p
        name = spec["name"]
        tags = {
            "managed-by": TAG,
            f"{TAG}.revision": revision[:12],
            f"{TAG}.path": spec.get("_path", ""),
        }

        if p.action == "noop":
            if not any(d.get("rolloutState") == "IN_PROGRESS" for d in svc["deployments"]):
                self._tag(svc["serviceArn"], {**tags, f"{TAG}.status": "Synced"})
            return p
        if p.action == "progressing":
            return p
        if p.action == "blocked":
            self._tag(svc["serviceArn"], {f"{TAG}.status": "Failed"})
            return p

        if svc is not None and not p.td_changed:
            td_arn = svc["taskDefinition"]  # 개수만 다르면 새 revision 을 만들지 않는다 (태스크 교체 없이 스케일만)
        else:
            td_arn = self.ecs.register_task_definition(**td)["taskDefinition"]["taskDefinitionArn"]
        tags.update({f"{TAG}.spec": p.spec_hash, f"{TAG}.applied-at": str(int(time.time())), f"{TAG}.status": "Progressing"})
        if p.action == "create":
            kw = dict(
                cluster=self.cluster,
                serviceName=name,
                taskDefinition=td_arn,
                desiredCount=int(spec["desiredCount"]),
                launchType="FARGATE",
                networkConfiguration={
                    "awsvpcConfiguration": {
                        "subnets": self.platform["net/subnets"].split(","),
                        "securityGroups": [self.platform["net/app-sg"]],
                        "assignPublicIp": "DISABLED",
                    }
                },
                deploymentConfiguration=render.deployment_config(spec),
                enableECSManagedTags=True,
                propagateTags="SERVICE",
                tags=[{"key": k, "value": v} for k, v in tags.items()],
            )
            lb = spec.get("loadBalancer")
            if lb:
                kw["loadBalancers"] = [
                    {
                        "targetGroupArn": self.platform[f"alb/tg/{lb['targetGroup']}"],
                        "containerName": name,
                        "containerPort": int(lb["containerPort"]),
                    }
                ]
                kw["healthCheckGracePeriodSeconds"] = 30
            arn = self.ecs.create_service(**kw)["service"]["serviceArn"]
            log("applied", service=name, action="create", taskDefinition=td_arn, serviceArn=arn)
        else:
            self.ecs.update_service(
                cluster=self.cluster,
                service=name,
                taskDefinition=td_arn,
                desiredCount=int(spec["desiredCount"]),
                deploymentConfiguration=render.deployment_config(spec),
            )
            self._tag(svc["serviceArn"], tags)
            log("applied", service=name, action="update", taskDefinition=td_arn, changes=p.changes)
        return p

    def _tag(self, arn: str, tags: dict) -> None:
        self.ecs.tag_resource(resourceArn=arn, tags=[{"key": k, "value": v} for k, v in tags.items()])
