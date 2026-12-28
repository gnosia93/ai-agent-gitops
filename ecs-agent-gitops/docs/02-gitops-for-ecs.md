# Module 2. ECS 를 위한 GitOps (30m)

## 목표
- `service.yaml` → reconciler → ECS 흐름을 이해한다.
- PR → 승인 → 병합 → 1~2분 안에 배포되는 것을 확인한다.
- drift(콘솔/CLI 로 직접 바꾼 것)가 Git 상태로 되돌아가는 것을 본다.
- circuit breaker 롤백이 일어나면 reconciler 가 왜 **"Failed" 로 멈추는지** 이해한다. 에이전트가 감지하는 핵심 신호다.

## 2-1. reconciler 동작 원리

```mermaid
flowchart TD
  A[EventBridge Scheduler 1분] --> B[Gitea main HEAD 의 deploy/*/service.yaml 읽기]
  B --> C[SSM 플랫폼 값으로 렌더링<br/>Task Definition + 서비스 설정]
  C --> D{live 와 비교}
  D -->|같음| E[noop · gitops.status=Synced]
  D -->|서비스 없음| F[create]
  D -->|다름 · 새 spec| G[RegisterTaskDefinition + UpdateService<br/>gitops.spec=hash, status=Progressing]
  D -->|다름 · 같은 spec 이 롤백됨| H[blocked · status=Failed<br/>새 커밋을 기다림]
  D -->|다름 · 같은 spec 인데 롤백 아님| I[drift → 다시 적용 = selfHeal]
```

| 서비스 태그 | 의미 |
| --- | --- |
| `gitops.revision` | 마지막으로 적용한 Git 커밋 |
| `gitops.spec` | 적용한 desired state 의 hash |
| `gitops.status` | `Synced` / `Progressing` / `Failed` |

`ops/reconciler/engine.py` 의 `plan_one()` 을 열어 위 분기를 코드로 확인합니다.

수동으로 plan 만 돌려 볼 수도 있습니다 (작업용 EC2 에서, Gitea 터널 사용):

```bash
cd ~/agentops-ecs-gitops/ops
python3.12 -m venv .venv && . .venv/bin/activate && pip install -q -r requirements-dev.txt
GITEA_URL=http://localhost:3000 AWS_REGION=ap-northeast-2 python -m reconciler plan
```

## 2-2. PR 로 배포하기

```bash
cd ~/agentops-ecs-gitops
git switch -c feat/version-bump
sed -i 's/    VERSION: v1$/    VERSION: v1-gitops/' deploy/orders/service.yaml
git commit -am "feat: VERSION 표시 변경"
git push -u origin feat/version-bump
PR=$(./scripts/gitea.py pr-create feat/version-bump "feat: VERSION 표시 변경")
./scripts/gitea.py pr-merge $PR          # → 실패: 승인이 없다 (자기 PR 은 자기가 승인할 수 없음)
./scripts/gitea.py pr-merge $PR --force  # 관리자 강제 병합 (운영에서는 동료가 승인)
git switch main && git pull && git branch -D feat/version-bump
```

```bash
watch -n 10 "aws ecs describe-services --cluster agentops-ecs --services orders --include TAGS \
  --query 'services[0].{td:taskDefinition,deployments:deployments[].[status,rolloutState,runningCount],tags:tags}' --output yaml"
curl -s $(terraform -chdir=infra output -raw alb_url)/orders; echo     # "version": "v1-gitops"
```

GameDay 복구 기준점 태그:

```bash
git tag baseline && git push origin baseline
```

## 2-3. Drift 와 selfHeal

```bash
aws ecs update-service --cluster agentops-ecs --service orders --desired-count 5 --query service.desiredCount
# 1~2분 뒤
aws ecs describe-services --cluster agentops-ecs --services orders --query 'services[0].desiredCount'   # 2
aws logs tail /agentops-ecs/platform --log-stream-name-prefix reconciler --since 5m --format short | grep drift
```

## 2-4. 왜 "Failed" 에서 멈추는가

배포가 실패하면 ECS circuit breaker 가 이전 Task Definition 으로 롤백합니다. 서비스는 살아 있지만 **Git 은 여전히 실패한 spec 을 가리킵니다.**
reconciler 가 이것을 drift 로 보고 다시 배포하면 "배포 → 실패 → 롤백" 이 1분마다 반복됩니다. 그래서 reconciler 는

- 롤백을 감지하면 `gitops.status=Failed` 로 표시하고
- **같은 spec 은 다시 적용하지 않고** 새 커밋을 기다립니다.

> **토론 포인트**
> 1. 롤백으로 서비스가 살아났으니 장애는 끝난 걸까? → 아니다. Git 과 실제가 어긋난 상태이고, 다음 배포(다른 사람의 PR)가 이 실패한 변경을 같이 싣고 나간다.
> 2. 그래서 사람이든 에이전트든 **Git 을 고치는 PR** 로 끝내야 한다. Module 06 의 GameDay 는 모두 이 상황에서 시작한다.

## 확인
- [ ] PR 병합 → 1~2분 뒤 새 Task Definition 으로 배포, `gitops.status=Synced`
- [ ] desiredCount drift 가 Git 값으로 복구
- [ ] `baseline` 태그 push
