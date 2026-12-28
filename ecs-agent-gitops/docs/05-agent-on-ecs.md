# Module 5. 에이전트를 GitOps 로 배포하기 (25m)

## 목표
- 에이전트를 사람의 터미널이 아니라 **ECS 서비스로 24시간** 돌린다.
- 에이전트 자신도 `deploy/ops-agent/service.yaml` 로 배포한다. **에이전트를 켜고, 쓰기를 허용하는 것도 PR** 이다.
- 읽기 전용 Task Role 과 `ops-agent` Git 신원이 실제로 강제되는지 확인한다.

## 5-1. 배포 spec 살펴보기

`deploy/ops-agent/service.yaml`:

| 항목 | 값 | 의미 |
| --- | --- | --- |
| `desiredCount` | `0` | 처음엔 꺼져 있음 |
| `taskRole` | `ops-agent` | `agentops-ecs-ops-agent` Role: Describe/List/Get + Bedrock 호출만 |
| `command` | `ops_agent watch` | 60초마다 감지 → 조사 |
| `secrets.GITEA_TOKEN` | `gitea-agent-token` | Secrets Manager 의 토큰을 ECS 가 주입 (Module 01 에서 저장) |
| `writablePaths` | `/tmp` | 루트 FS 는 읽기 전용, `/tmp` 만 태스크 임시 스토리지로 |
| `AGENT_DRY_RUN` | `"true"` | PR/이슈를 만들지 않고 로그만 |
| `deployment` | min 0 / max 100 | 단일 인스턴스 (중복 조사 방지) |

## 5-2. 에이전트 켜기 (PR #1: desiredCount 0 → 1, dry-run 유지)

```bash
cd ~/agentops-ecs-gitops
git switch -c platform/enable-agent
sed -i 's/^desiredCount: 0 .*/desiredCount: 1/' deploy/ops-agent/service.yaml
git commit -am "platform: ops-agent 켜기 (dry-run)"
git push -u origin platform/enable-agent
PR=$(./scripts/gitea.py pr-create platform/enable-agent "platform: ops-agent 켜기 (dry-run)")
./scripts/gitea.py pr-merge $PR --force
git switch main && git pull && git branch -D platform/enable-agent
```

1~2분 뒤:

```bash
aws ecs describe-services --cluster agentops-ecs --services ops-agent --query 'services[0].[runningCount,deployments[0].rolloutState]'
aws logs tail /agentops-ecs/services --log-stream-name-prefix ops-agent --since 5m --format short     # watch_start
```

## 5-3. 권한이 실제로 강제되는지 확인

에이전트 Role 로 쓰기를 시도해 봅니다 (시뮬레이션):

```bash
ROLE=$(aws iam get-role --role-name agentops-ecs-ops-agent --query Role.Arn --output text)
aws iam simulate-principal-policy --policy-source-arn $ROLE \
  --action-names ecs:DescribeServices logs:FilterLogEvents ecs:UpdateService ecs:RegisterTaskDefinition secretsmanager:GetSecretValue iam:PutRolePolicy \
  --query 'EvaluationResults[].[EvalActionName,EvalDecision]' --output table
# DescribeServices / FilterLogEvents: allowed
# UpdateService / RegisterTaskDefinition / GetSecretValue / PutRolePolicy: implicitDeny

# Bedrock 은 리소스가 inference profile 로 제한돼 있으므로 ARN 을 지정해서 확인한다 (지정하지 않으면 "*" 로 평가돼 deny 로 보임)
ACCT=$(aws sts get-caller-identity --query Account --output text)
aws iam simulate-principal-policy --policy-source-arn $ROLE --action-names bedrock:InvokeModel \
  --resource-arns arn:aws:bedrock:ap-northeast-2:$ACCT:inference-profile/global.anthropic.claude-opus-5-5 \
  --query 'EvaluationResults[].[EvalActionName,EvalDecision]' --output table     # allowed
```

Gitea 신원:

```bash
curl -s -H "Authorization: token $AGENT_TOKEN" localhost:3000/api/v1/user | jq .login, .is_admin   # "ops-agent", false
```

## 5-4. dry-run 동작 확인

```bash
./scenarios/break.sh 1
aws logs tail /agentops-ecs/services --log-stream-name-prefix ops-agent --follow --format short \
  | grep -E 'incident_detected|dry_run_pr|investigation_end'
```

배포 실패 → 롤백(3~5분) → `gitops.status=Failed` → 1분 안에 `incident_detected` → `dry_run_pr`. Gitea 에는 아무것도 생기지 않습니다.

```bash
./scenarios/reset.sh
```

## 5-5. 쓰기 허용 (PR #2: AGENT_DRY_RUN true → false)

```bash
git switch -c platform/agent-live
sed -i 's/AGENT_DRY_RUN: "true".*/AGENT_DRY_RUN: "false"/' deploy/ops-agent/service.yaml
git diff
git commit -am "platform: ops-agent PR 생성 허용"
git push -u origin platform/agent-live
PR=$(./scripts/gitea.py pr-create platform/agent-live "platform: ops-agent PR 생성 허용")
./scripts/gitea.py pr-merge $PR --force
git switch main && git pull && git branch -D platform/agent-live
```

> **토론 포인트: 에이전트가 자기 설정을 바꾸는 PR 을 연다면?**
> - `policy.py` 의 허용 경로는 `deploy/orders/` 뿐이라 `deploy/ops-agent/` 는 스테이징 단계에서 거부됩니다.
> - 허용 경로 자체도 `deploy/ops-agent/service.yaml` 의 환경 변수라, 바꾸려면 사람이 PR 을 열어야 합니다.
> - 에이전트 Role 에는 `iam:*` 도 `ecs:Update*` 도 없으므로, 코드가 바뀌어도 권한을 스스로 늘릴 수 없습니다.

## 확인
- [ ] ops-agent 서비스 running 1, `watch_start` 로그
- [ ] IAM 시뮬레이션: 읽기 allowed, 쓰기·Secret 읽기 denied
- [ ] dry-run 상태에서 장애 감지 → `dry_run_pr` 로그
- [ ] `AGENT_DRY_RUN=false` 반영
