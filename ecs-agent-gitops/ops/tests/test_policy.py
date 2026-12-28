from ops_agent import policy

ALLOWED = ("deploy/orders/",)
P = "deploy/orders/service.yaml"

BASE = """\
name: orders
desiredCount: 2
cpu: 256
memory: 512
taskRole: orders
loadBalancer:
  targetGroup: orders
  containerPort: 8080
container:
  image: 123456789012.dkr.ecr.ap-northeast-2.amazonaws.com/agentops-ecs/orders:v1
  port: 8080
  readonlyRootFilesystem: true
  environment:
    ALLOC_MB: "32"
"""


def test_minimal_change_passes():
    assert policy.check_file(P, BASE, BASE.replace('"32"', '"16"'), ALLOWED) == []


def test_memory_bump_valid_combo():
    assert policy.check_file(P, BASE, BASE.replace("memory: 512", "memory: 1024"), ALLOWED) == []


def test_invalid_fargate_combo():
    v = policy.check_file(P, BASE, BASE.replace("memory: 512", "memory: 4096"), ALLOWED)
    assert any("Fargate" in x for x in v)


def test_outside_allowed_path():
    v = policy.check_file("deploy/ops-agent/service.yaml", BASE, BASE.replace("desiredCount: 2", "desiredCount: 1"), ALLOWED)
    assert any("허용 경로" in x for x in v)


def test_frozen_task_role():
    v = policy.check_file(P, BASE, BASE.replace("taskRole: orders", "taskRole: admin"), ALLOWED)
    assert any("taskRole" in x for x in v)


def test_foreign_image_rejected():
    v = policy.check_file(P, BASE, BASE.replace("123456789012.dkr.ecr.ap-northeast-2.amazonaws.com/agentops-ecs/orders:v1", "docker.io/library/nginx:latest"), ALLOWED)
    assert any("image" in x for x in v)


def test_readonly_fs_removal_rejected():
    v = policy.check_file(P, BASE, BASE.replace("readonlyRootFilesystem: true", "readonlyRootFilesystem: false"), ALLOWED)
    assert any("readonlyRootFilesystem" in x for x in v)


def test_desired_count_bound():
    assert policy.check_file(P, BASE, BASE.replace("desiredCount: 2", "desiredCount: 0"), ALLOWED)
    assert policy.check_file(P, BASE, BASE.replace("desiredCount: 2", "desiredCount: 50"), ALLOWED)


def test_changeset_limits():
    files = {f"deploy/orders/{i}/service.yaml": (None, BASE) for i in range(3)}
    assert any("초과" in x for x in policy.check_changeset(files, ALLOWED))
