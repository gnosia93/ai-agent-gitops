from ops_agent import policy

ALLOWED = ("gitops/workloads/",)

BASE = """\
apiVersion: apps/v1
kind: Deployment
metadata:
  name: orders
spec:
  replicas: 2
  template:
    spec:
      securityContext:
        runAsNonRoot: true
      containers:
        - name: orders
          image: sample-app
          securityContext:
            allowPrivilegeEscalation: false
            readOnlyRootFilesystem: true
            capabilities:
              drop: ["ALL"]
"""


def test_minimal_change_passes():
    new = BASE.replace("replicas: 2", "replicas: 3")
    assert policy.check_file("gitops/workloads/sample-app/deployment.yaml", BASE, new, ALLOWED) == []


def test_outside_allowed_path():
    v = policy.check_file("gitops/platform/ops-agent/rbac.yaml", None, "kind: ConfigMap\n", ALLOWED)
    assert any("허용 경로" in x for x in v)


def test_path_traversal():
    v = policy.check_file("gitops/workloads/../platform/x.yaml", None, "kind: ConfigMap\n", ALLOWED)
    assert v


def test_privileged_rejected():
    new = BASE.replace("allowPrivilegeEscalation: false", "privileged: true")
    v = policy.check_file("gitops/workloads/sample-app/deployment.yaml", BASE, new, ALLOWED)
    assert any("privileged" in x for x in v)


def test_security_weakening_rejected():
    new = BASE.replace("            readOnlyRootFilesystem: true\n", "")
    v = policy.check_file("gitops/workloads/sample-app/deployment.yaml", BASE, new, ALLOWED)
    assert any("readOnlyRootFilesystem" in x for x in v)


def test_forbidden_kind():
    v = policy.check_file("gitops/workloads/x/secret.yaml", None, "apiVersion: v1\nkind: Secret\n", ALLOWED)
    assert any("Secret" in x for x in v)


def test_replicas_bound():
    new = BASE.replace("replicas: 2", "replicas: 50")
    assert policy.check_file("gitops/workloads/sample-app/deployment.yaml", BASE, new, ALLOWED)


def test_invalid_yaml():
    v = policy.check_file("gitops/workloads/a.yaml", None, "a: [", ALLOWED)
    assert any("YAML" in x for x in v)


def test_changeset_limits():
    files = {f"gitops/workloads/a{i}.yaml": (None, f"k: {i}\n") for i in range(4)}
    assert any("초과" in x for x in policy.check_changeset(files, ALLOWED))
    assert policy.check_changeset({}, ALLOWED)
