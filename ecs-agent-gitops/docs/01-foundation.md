# Module 1. Foundation: ECS + Gitea + reconciler (35m)

## 목표
- Terraform 으로 **플랫폼 계층**(VPC, ECS 클러스터, ALB, ECR, Gitea, IAM, reconciler 스케줄)을 만든다.
- 앱 계층(서비스 desired state)은 Git 에만 둔다. **Terraform 은 서비스를 만들지 않는다.** 서비스는 reconciler 가 Git 을 보고 만든다.
- 사람(`workshop`)과 에이전트(`ops-agent`)를 **서로 다른 Git 신원**으로 만든다.

## 1-1. 배포 (reconciler 는 아직 꺼 둔다)

```bash
cd ~/agentops-ecs-gitops/infra
terraform init
terraform apply            # 약 5~7분
```

## 1-2. 무엇이 만들어지나

| 파일 | 리소스 | 포인트 |
| --- | --- | --- |
| `vpc.tf` | VPC, subnet, NAT 1개 | 태스크는 모두 private subnet |
| `ecs.tf` | 클러스터(Container Insights), ALB + `orders` Target Group(`/healthz`), 보안 그룹, Cloud Map `agentops.local` | Target Group 은 플랫폼 소유, 서비스는 이름으로 참조 |
| `gitea.tf` | Gitea on Fargate + EFS, 관리자 비밀번호·에이전트 토큰 Secret | 인터넷 노출 없음. VPC 안에서는 `gitea.agentops.local:3000`, 사람은 SSM 터널 |
| `iam.tf` | execution / orders / reconciler / **ops-agent(읽기 전용)** / scheduler Role | ECS 에 쓰는 주체는 reconciler 하나뿐 |
| `reconciler.tf` | reconciler Task Definition + EventBridge Scheduler `rate(1 minute)` | `reconcile_enabled=false` 로 시작 |
| `ssm.tf` | `/agentops-ecs/*` 파라미터 | service.yaml 의 이름(`taskRole: orders`)을 ARN 으로 바꿀 때 reconciler 가 읽음 |

> **토론 포인트: 에이전트의 권한은 어디서 제한하나?**
> - AWS 권한: `agentops-ecs-ops-agent` Task Role (Describe/List/Get + Bedrock 호출). `ecs:UpdateService` 가 **없다**
> - 변경 권한: Gitea 의 별도 계정(write, 관리자 아님) + main 보호(직접 push 금지, 사람 승인 1개)
> - 변경 내용: 코드 가드레일 `policy.py` (Module 04)
> - 적용 권한: reconciler Role 만 ECS 를 바꿀 수 있고, reconciler 는 **main 에 병합된 것만** 적용한다

## 1-3. 이미지 빌드 & push

```bash
cd ~/agentops-ecs-gitops
./scripts/build-push.sh orders v1
./scripts/build-push.sh ops v1       # reconciler 와 에이전트가 같이 쓰는 이미지
```

## 1-4. Gitea 접속 (SSM 터널)

```bash
./scripts/gitea-tunnel.sh > /tmp/gitea-tunnel.log 2>&1 &
sleep 5 && curl -s localhost:3000/api/v1/version
export GITEA_PASSWORD=$(terraform -chdir=infra output -raw gitea_admin_password)   # Gitea: workshop / 이 값
```

> 브라우저로 보려면 내 PC 에서 작업용 EC2 로 한 번 더 SSM 포트 포워딩(3000)을 겁니다. 터널이 끊기면 위 명령을 다시 실행합니다.

## 1-5. 저장소와 에이전트 계정 만들기

```bash
export AGENT_TOKEN=$(./scripts/gitea.py bootstrap)
# 에이전트 토큰은 Secrets Manager 에만 둔다. ECS 가 태스크 시작 시 환경 변수로 주입한다
aws secretsmanager put-secret-value --secret-id agentops-ecs/gitea-agent-token --secret-string "$AGENT_TOKEN" >/dev/null
```

## 1-6. 첫 push 와 브랜치 보호

```bash
./scripts/configure-repo.sh
git init -b main && git add . && git commit -m "initial import"
git remote add origin "http://workshop:${GITEA_PASSWORD}@localhost:3000/workshop/agentops-ecs-gitops.git"
git push -u origin main
./scripts/gitea.py protect
```

| 규칙 | 의미 |
| --- | --- |
| `enable_push: false` | **누구도** main 에 직접 push 불가 |
| `required_approvals: 1` | 승인 1개가 있어야 병합. 에이전트 PR 은 사람(`workshop`)이 승인 |
| `block_admin_merge_override: false` | 관리자 강제 병합 허용 (GameDay 장애 주입 때만 사용) |

## 1-7. reconciler 켜기

```bash
terraform -chdir=infra apply -var reconcile_enabled=true
```

1~2분 뒤 reconciler 가 Git 을 읽고 `orders` 서비스(desired 2)와 `ops-agent` 서비스(desired 0)를 만듭니다.

```bash
aws logs tail /agentops-ecs/platform --log-stream-name-prefix reconciler --since 5m --format short | grep -E "plan|applied|error"
aws ecs list-services --cluster agentops-ecs
curl -s $(terraform -chdir=infra output -raw alb_url)/orders; echo
```

> `terraform.tfvars` 에 `reconcile_enabled = true` 를 적어 두면 이후 `terraform apply` 때 다시 꺼지지 않습니다.

## 확인
- [ ] Gitea 에 `workshop/agentops-ecs-gitops` 저장소, `ops-agent` 사용자
- [ ] main 직접 push 가 거부됨
- [ ] reconciler 로그에 `applied ... action: create`
- [ ] ALB 로 `/orders` 응답
