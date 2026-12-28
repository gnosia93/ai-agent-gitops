# 정리 (10m)

reconciler 가 만든 서비스(`orders`, `ops-agent`)는 Terraform 이 모르는 리소스입니다. 먼저 reconciler 를 끄고 서비스를 지운 뒤 인프라를 삭제합니다.

```bash
cd ~/agentops-ecs-gitops

# 1. reconciler 정지 (지운 서비스를 다시 만들지 않게)
terraform -chdir=infra apply -var reconcile_enabled=false
aws scheduler get-schedule --name agentops-ecs-reconcile --query State --output text   # DISABLED 여야 다음 단계로

# 2. reconciler 가 만든 서비스 삭제
for s in orders ops-agent; do
  aws ecs delete-service --cluster agentops-ecs --service $s --force --query service.status --output text
done
aws ecs wait services-inactive --cluster agentops-ecs --services orders ops-agent

# 3. reconciler 가 등록한 Task Definition 정리 (선택)
for td in $(aws ecs list-task-definitions --family-prefix agentops-ecs- --query 'taskDefinitionArns[]' --output text); do
  aws ecs deregister-task-definition --task-definition $td >/dev/null
done

# 4. Gitea 터널 종료
pkill -f "ssm start-session" || true

# 5. 인프라 삭제 (ECS, Gitea, EFS, ALB, ECR, IAM, SSM, VPC)
terraform -chdir=infra destroy
```

- 1단계를 건너뛰면 서비스를 지우는 사이 reconciler 가 Git 을 보고 서비스를 다시 만들고, 그러면 클러스터 삭제가 막힙니다. (테스트 중 실제로 겪은 일입니다. 그때는 `aws ecs list-services` 로 다시 생긴 서비스를 찾아 지우면 됩니다.)
- ECR 저장소는 `force_delete = true` 라 이미지가 남아 있어도 삭제됩니다.
- Secrets Manager 비밀은 `recovery_window_in_days = 0` 이라 즉시 삭제됩니다.
- 작업용 EC2 와 그 instance role 은 이 워크샵이 만든 것이 아니므로 그대로 둡니다.

확인:

```bash
aws ecs list-clusters --query "clusterArns[?contains(@,'agentops-ecs')]"
aws efs describe-file-systems --query "FileSystems[?Name=='agentops-ecs-gitea']"
```
