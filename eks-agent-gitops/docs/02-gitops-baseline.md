# Module 2. GitOps 기본기 (30m)

## 목표
- App of Apps 로 Argo CD 가 저장소 전체를 관리하게 만든다.
- PR → 승인 → 병합 → Argo CD sync 흐름을 손으로 한 번 해 본다.
- selfHeal 이 drift 를 어떻게 지우는지 확인한다. **에이전트가 클러스터를 직접 고치면 안 되는 이유**가 여기서 나온다.

## 2-1. 이미지 빌드 & push

```bash
cd ~/agentops-eks-gitops
./scripts/build-push.sh sample-app v1
./scripts/build-push.sh ops-agent v1     # Module 05 에서 쓸 에이전트 이미지도 미리 올려 둔다
```

## 2-2. 부트스트랩: 사람이 하는 마지막 kubectl apply

```bash
kubectl apply -f gitops/bootstrap/root-app.yaml
kubectl -n argocd get applications -w      # root → sample-app, ops-agent 가 생기고 Synced/Healthy 가 될 때까지
```

```bash
kubectl -n shop get deploy,pods
kubectl -n shop port-forward svc/orders 9090:80 &
curl -s localhost:9090/orders; echo
```

> `ops-agent` 앱은 `replicas: 0` 이라 파드 없이 Synced/Healthy 입니다. Module 05 에서 PR 로 켭니다.

## 2-3. PR 로 배포하기

```bash
git switch -c feat/version-bump
sed -i 's/value: v1$/value: v1-gitops/' gitops/workloads/sample-app/deployment.yaml
git commit -am "feat: VERSION 표시 변경"
git push -u origin feat/version-bump
PR=$(./scripts/gitea.py pr-create feat/version-bump "feat: VERSION 표시 변경")
./scripts/gitea.py pr-merge $PR          # → 실패: 승인이 없다 (자기 PR 은 자기가 승인할 수 없음)
```

브랜치 보호가 동작하는 것을 확인했으면, 이번에는 관리자 강제 병합으로 넣습니다 (운영에서는 동료가 승인):

```bash
./scripts/gitea.py pr-merge $PR --force
git switch main && git pull && git branch -D feat/version-bump
```

1~2분 안에 Argo CD 가 새 revision 을 sync 합니다 (폴링 주기 60s):

```bash
kubectl -n argocd get application sample-app -o jsonpath='{.status.sync.revision}{"\n"}'
git rev-parse HEAD             # 같은 값이어야 한다
kubectl -n shop rollout status deploy/orders
# port-forward 는 연결할 때 고른 파드 하나에 붙는다. 롤아웃으로 파드가 바뀌었으면 다시 띄운다
kill %?port-forward 2>/dev/null; kubectl -n shop port-forward svc/orders 9090:80 &
curl -s localhost:9090/orders; echo     # "version": "v1-gitops"
```

이 상태를 GameDay 복구 기준점으로 태그합니다:

```bash
git tag baseline && git push origin baseline
```

## 2-4. Drift 와 selfHeal

누군가 급하게 kubectl 로 클러스터를 고쳤다고 해 봅시다.

```bash
kubectl -n shop scale deploy/orders --replicas=5
kubectl -n shop get deploy orders -w       # 잠시 5 → 곧 2 로 돌아온다
```

Argo CD 가 무엇을 했는지 확인합니다:

```bash
kubectl -n argocd get application sample-app \
  -o jsonpath='{.status.operationState.operation.initiatedBy}{"\n"}{.status.operationState.message}{"\n"}'
```

> **토론 포인트**
> 1. selfHeal 이 켜진 클러스터에서 에이전트가 `kubectl patch` 로 장애를 고치면 어떻게 될까? → 몇 초 뒤 Argo CD 가 되돌린다. 고친 것처럼 보였다가 다시 장애가 나고, 이력도 남지 않는다.
> 2. 그렇다면 긴급 조치는? → **되돌리는 PR(revert)** 이 가장 빠르고 안전한 롤백이다. Argo CD 의 sync 를 끄는 것은 GitOps 를 포기하는 것이므로 최후 수단이다.
> 3. 그래서 이 워크샵의 에이전트는 **조사는 클러스터에서, 조치는 Git 에서** 한다.
> 4. selfHeal 은 **Git 에 적힌 필드**만 되돌린다. Git 에 없는 필드를 새로 추가한 변경은 그대로 남는다 (GameDay 시나리오 5 에서 확인).

## 확인
- [ ] `root`, `sample-app`, `ops-agent` 앱이 Synced / Healthy
- [ ] 승인 없는 PR 병합이 거부됨
- [ ] PR 병합 → Argo CD revision 이 HEAD 와 일치
- [ ] `baseline` 태그 push 완료
