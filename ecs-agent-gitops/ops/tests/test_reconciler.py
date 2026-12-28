import yaml

from reconciler import render

PLATFORM = {
    "logs/group": "/agentops-ecs/services",
    "iam/execution-role": "arn:aws:iam::1:role/exec",
    "iam/task-role/orders": "arn:aws:iam::1:role/orders",
    "secrets/tok": "arn:aws:secretsmanager:ap-northeast-2:1:secret:tok-abc",
}

SPEC = yaml.safe_load(
    """
name: orders
desiredCount: 2
cpu: 256
memory: 512
taskRole: orders
container:
  image: 1.dkr.ecr.ap-northeast-2.amazonaws.com/agentops-ecs/orders:v1
  port: 8080
  environment: {B: "2", A: 1}
  secrets: {TOKEN: tok}
"""
)


def test_render_task_definition():
    td = render.task_definition(SPEC, PLATFORM, "ap-northeast-2")
    c = td["containerDefinitions"][0]
    assert td["family"] == "agentops-ecs-orders"
    assert td["cpu"] == "256" and td["memory"] == "512"
    assert [e["name"] for e in c["environment"]] == ["A", "B"]  # 정렬 → 비교 안정성
    assert c["environment"][0]["value"] == "1"  # 문자열화
    assert c["secrets"] == [{"name": "TOKEN", "valueFrom": PLATFORM["secrets/tok"]}]
    assert c["readonlyRootFilesystem"] is True
    assert c["portMappings"] == [{"containerPort": 8080, "protocol": "tcp"}]


def test_normalize_ignores_registration_metadata():
    td = render.task_definition(SPEC, PLATFORM, "ap-northeast-2")
    live = {**td, "revision": 7, "status": "ACTIVE", "registeredAt": "x", "compatibilities": ["EC2", "FARGATE"]}
    live["containerDefinitions"] = [{**td["containerDefinitions"][0], "cpu": 0, "mountPoints": [], "volumesFrom": []}]
    assert render.normalize_td(live) == render.normalize_td(td)


def test_diff_and_hash():
    a = render.normalize_td(render.task_definition(SPEC, PLATFORM, "ap-northeast-2"))
    spec2 = {**SPEC, "container": {**SPEC["container"], "image": SPEC["container"]["image"].replace(":v1", ":v2")}}
    b = render.normalize_td(render.task_definition(spec2, PLATFORM, "ap-northeast-2"))
    d = render.diff(a, b)
    assert len(d) == 1 and d[0].startswith("container.image")
    assert render.spec_hash(a, 2) != render.spec_hash(b, 2)
    assert render.spec_hash(a, 2) != render.spec_hash(a, 3)


def test_missing_platform_param():
    import pytest

    with pytest.raises(KeyError):
        render.task_definition({**SPEC, "taskRole": "nope"}, PLATFORM, "ap-northeast-2")


def test_writable_paths():
    spec = {**SPEC, "container": {**SPEC["container"], "writablePaths": ["/tmp"]}}
    td = render.task_definition(spec, PLATFORM, "ap-northeast-2")
    assert td["volumes"] == [{"name": "rw0"}]
    assert td["containerDefinitions"][0]["mountPoints"] == [{"sourceVolume": "rw0", "containerPath": "/tmp", "readOnly": False}]
    assert render.normalize_td(td)["container"]["writablePaths"] == ["/tmp"]


def test_count_only_drift_reuses_task_definition():
    from unittest import mock

    from reconciler import engine

    td = render.task_definition(SPEC, PLATFORM, "ap-northeast-2")
    rec = engine.Reconciler.__new__(engine.Reconciler)
    rec.region, rec.platform, rec.cluster = "ap-northeast-2", PLATFORM, "c"
    rec.ecs = mock.Mock()
    h = render.spec_hash(render.normalize_td(td), 2)
    svc = {
        "serviceArn": "arn:svc", "taskDefinition": "arn:td:1", "desiredCount": 5, "deployments": [{"rolloutState": "COMPLETED"}],
        "events": [], "tags": [{"key": "gitops.spec", "value": h}, {"key": "gitops.status", "value": "Synced"}],
    }
    rec.ecs.describe_services.return_value = {"services": [{**svc, "status": "ACTIVE"}]}
    rec.ecs.describe_task_definition.return_value = {"taskDefinition": td}
    p = rec.apply_one(SPEC, "rev")
    assert p.action == "update" and p.reason.startswith("drift") and not p.td_changed
    rec.ecs.register_task_definition.assert_not_called()
    assert rec.ecs.update_service.call_args.kwargs["taskDefinition"] == "arn:td:1"
    assert rec.ecs.update_service.call_args.kwargs["desiredCount"] == 2
