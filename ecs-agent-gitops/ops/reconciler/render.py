"""service.yaml → ECS Task Definition / Service 파라미터.

플랫폼 값(서브넷, 보안 그룹, IAM Role, Target Group, Secret ARN)은 Git 에 직접 쓰지 않고
Terraform 이 만든 SSM Parameter(/agentops-ecs/...)에서 이름으로 찾는다.
"""

from __future__ import annotations

import hashlib
import json
import os

import boto3

PREFIX = os.getenv("PLATFORM_PREFIX", "agentops-ecs")


def load_platform(region: str) -> dict[str, str]:
    ssm = boto3.client("ssm", region_name=region)
    out = {}
    for page in ssm.get_paginator("get_parameters_by_path").paginate(Path=f"/{PREFIX}/", Recursive=True):
        for p in page["Parameters"]:
            out[p["Name"][len(PREFIX) + 2 :]] = p["Value"]  # "/agentops-ecs/net/subnets" -> "net/subnets"
    return out


def _need(platform: dict, key: str) -> str:
    if key not in platform:
        raise KeyError(f"SSM parameter /{PREFIX}/{key} 가 없습니다")
    return platform[key]


def task_definition(spec: dict, platform: dict, region: str) -> dict:
    c = spec["container"]
    name = spec["name"]
    cdef = {
        "name": name,
        "image": c["image"],
        "essential": True,
        "environment": sorted(
            [{"name": k, "value": str(v)} for k, v in (c.get("environment") or {}).items()], key=lambda e: e["name"]
        ),
        "secrets": sorted(
            [{"name": k, "valueFrom": _need(platform, f"secrets/{v}")} for k, v in (c.get("secrets") or {}).items()],
            key=lambda e: e["name"],
        ),
        "readonlyRootFilesystem": bool(c.get("readonlyRootFilesystem", True)),
        "logConfiguration": {
            "logDriver": "awslogs",
            "options": {
                "awslogs-group": _need(platform, "logs/group"),
                "awslogs-region": region,
                "awslogs-stream-prefix": name,
            },
        },
    }
    if c.get("port"):
        cdef["portMappings"] = [{"containerPort": int(c["port"]), "protocol": "tcp"}]
    if c.get("command"):
        cdef["command"] = list(c["command"])
    # readonlyRootFilesystem 을 유지하면서 쓰기가 필요한 경로(/tmp 등)만 태스크 임시 스토리지 볼륨으로 연다
    writable = list(c.get("writablePaths") or [])
    volumes = [{"name": f"rw{i}"} for i in range(len(writable))]
    if writable:
        cdef["mountPoints"] = [{"sourceVolume": f"rw{i}", "containerPath": path, "readOnly": False} for i, path in enumerate(writable)]
    td = {
        "family": f"{PREFIX}-{name}",
        "networkMode": "awsvpc",
        "requiresCompatibilities": ["FARGATE"],
        "cpu": str(spec["cpu"]),
        "memory": str(spec["memory"]),
        "runtimePlatform": {"cpuArchitecture": "X86_64", "operatingSystemFamily": "LINUX"},
        "executionRoleArn": _need(platform, "iam/execution-role"),
        "taskRoleArn": _need(platform, f"iam/task-role/{spec.get('taskRole', name)}"),
        "containerDefinitions": [cdef],
    }
    if volumes:
        td["volumes"] = volumes
    return td


def normalize_td(td: dict) -> dict:
    """비교용으로 Task Definition 에서 우리가 관리하는 필드만 남긴다 (등록 결과의 기본값·메타데이터 제거)."""
    c = td["containerDefinitions"][0]
    return {
        "cpu": str(td.get("cpu")),
        "memory": str(td.get("memory")),
        "executionRoleArn": td.get("executionRoleArn"),
        "taskRoleArn": td.get("taskRoleArn"),
        "container": {
            "name": c.get("name"),
            "image": c.get("image"),
            "environment": sorted(c.get("environment", []), key=lambda e: e["name"]),
            "secrets": sorted(c.get("secrets", []), key=lambda e: e["name"]),
            "readonlyRootFilesystem": bool(c.get("readonlyRootFilesystem", False)),
            "ports": [p["containerPort"] for p in c.get("portMappings", [])],
            "command": c.get("command") or [],
            "writablePaths": [m["containerPath"] for m in c.get("mountPoints", [])],
        },
    }


def deployment_config(spec: dict) -> dict:
    d = spec.get("deployment") or {}
    return {
        "minimumHealthyPercent": int(d.get("minimumHealthyPercent", 100)),
        "maximumPercent": int(d.get("maximumPercent", 200)),
        "deploymentCircuitBreaker": {"enable": bool(d.get("circuitBreaker", True)), "rollback": True},
    }


def spec_hash(td_norm: dict, desired_count: int) -> str:
    raw = json.dumps({"td": td_norm, "desiredCount": desired_count}, sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()[:12]


def diff(a: dict, b: dict, path: str = "") -> list[str]:
    """a(live) → b(desired) 필드 단위 차이."""
    out = []
    for k in sorted(set(a) | set(b)):
        p = f"{path}.{k}" if path else k
        va, vb = a.get(k), b.get(k)
        if isinstance(va, dict) and isinstance(vb, dict):
            out += diff(va, vb, p)
        elif va != vb:
            out.append(f"{p}: {json.dumps(va, ensure_ascii=False)} -> {json.dumps(vb, ensure_ascii=False)}")
    return out
