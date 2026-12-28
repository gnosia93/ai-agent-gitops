from ops_agent.detect import classify


def t(stopCode=None, reason="", containers=()):
    return {"stopCode": stopCode, "stoppedReason": reason, "containers": list(containers)}


def test_classify():
    assert classify(t("EssentialContainerExited", "Essential container in task exited", [{"exitCode": 137, "reason": "OutOfMemoryError: Container killed due to memory usage"}])) == "OOM"
    assert classify(t("TaskFailedToStart", "CannotPullContainerError: pull image manifest has been retried")) == "ImagePull"
    assert classify(t("ServiceSchedulerInitiated", "Task failed ELB health checks in (target-group arn)")) == "ELBHealthCheck"
    assert classify(t("EssentialContainerExited", "Essential container in task exited", [{"exitCode": 1}])) == "Crash"
    # 정상적인 배포/스케일 인으로 인한 중지는 신호가 아님
    assert classify(t("ServiceSchedulerInitiated", "Scaling activity initiated by (deployment ecs-svc/1)", [{"exitCode": 0}])) is None


def test_exit_137_without_reason():
    assert classify(t("ServiceSchedulerInitiated", "Scaling activity initiated by (deployment ecs-svc/1)", [{"exitCode": 137}])) == "Killed137"
