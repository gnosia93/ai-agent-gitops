# Module 5. 에이전트를 GitOps 로 배포하기 (25m)

## 목표
- 에이전트를 사람의 터미널이 아니라 **클러스터 안에서 24시간** 돌린다.
- 에이전트 자신도 GitOps 로 배포한다. **에이전트를 켜고, 쓰기를 허용하는 것도 PR** 이다.
- 신원(Pod Identity, `ops-agent` Git 계정)과 권한(read-only RBAC)이 실제로 강제되는지 확인한다.

## 5-1. 배포 매니페스트 살펴보기

`gitops/platform/ops-agent/`:

| 파일 | 내용 |
| --- | --- |
| `rbac.yaml` | ServiceAccount `ops-agent` + ClusterRole `ops-agent-readonly` (get/list/watch 만, **secrets 없음**) |
| `deployment.yaml` | `watch` 모드, `replicas: 0`, `AGENT_DRY_RUN=true`, Gitea 토큰은 Secret 참조 |
| `kustomization.yaml` | 이미지 `ops-agent:v1` |

AWS 권한은 Terraform 이 만든 Pod Identity association(`ops-agent/ops-agent` → IAM Role)으로 붙습니다. 파드에 액세스 키가 없습니다.

## 5-2. Secret 은 Git 밖에서

Gitea 토큰은 Git 에 넣지 않고 직접 만듭니다:

```bash
kubectl -n ops-agent create secret generic ops-agent-gitea --from-literal=token=$AGENT_TOKEN
```

> 운영에서는 External Secrets Operator + Secrets Manager 로 Secret 자체도 GitOps 로 관리합니다 (값은 Secrets Manager 에, 참조만 Git 에).

## 5-3. 에이전트 켜기 (PR #1: replicas 0 → 1, dry-run 유지)

```bash
cd ~/agentops-eks-gitops
git switch -c platform/enable-agent
sed -i 's/^  replicas: 0$/  replicas: 1/' gitops/platform/ops-agent/deployment.yaml
git commit -am "platform: ops-agent 켜기 (dry-run)"
git push -u origin platform/enable-agent
PR=$(./scripts/gitea.py pr-create platform/enable-agent "platform: ops-agent 켜기 (dry-run)")
./scripts/gitea.py pr-merge $PR --force
git switch main && git pull && git branch -D platform/enable-agent
```

```bash
kubectl -n ops-agent get pods -w
kubectl -n ops-agent logs deploy/ops-agent -f     # watch 루프. 장애가 없으면 조용하다
```

## 5-4. 권한이 실제로 강제되는지 확인

```bash
SA=system:serviceaccount:ops-agent:ops-agent
kubectl auth can-i list pods -A          --as=$SA   # yes
kubectl auth can-i get pods/log -n shop  --as=$SA   # yes
kubectl auth can-i get secrets -n shop   --as=$SA   # no
kubectl auth can-i patch deployments -A  --as=$SA   # no
kubectl auth can-i delete pods -A        --as=$SA   # no
```

AWS 신원:

```bash
kubectl -n ops-agent exec deploy/ops-agent -- python -c \
  "import boto3; print(boto3.client('sts').get_caller_identity()['Arn'])"
# arn:aws:sts::<account>:assumed-role/agentops-eks-ops-agent/eks-...
```

Gitea 신원:

```bash
curl -s -H "Authorization: token $AGENT_TOKEN" localhost:3000/api/v1/user | jq .login, .is_admin   # "ops-agent", false
```

## 5-5. dry-run 동작 확인

```bash
./scenarios/break.sh 1
kubectl -n ops-agent logs deploy/ops-agent -f | jq -c 'select(.event | test("incident|stage|dry_run|investigation_end")) | {event, fingerprint, title, report}'
```

1~2분 안에 `incident_detected` → `turn` 들 → `dry_run_pr` → `investigation_end` 가 보여야 합니다. Gitea 에는 아무것도 생기지 않습니다.

```bash
./scenarios/reset.sh
```

## 5-6. 쓰기 허용 (PR #2: AGENT_DRY_RUN true → false)

에이전트가 실제로 PR 을 열도록 바꾸는 것도 리뷰를 거친 변경이어야 합니다.

```bash
git switch -c platform/agent-live
python3 - <<'PY'
p = "gitops/platform/ops-agent/deployment.yaml"
s = open(p).read()
s = s.replace('- name: AGENT_DRY_RUN\n              value: "true"', '- name: AGENT_DRY_RUN\n              value: "false"')
open(p, "w").write(s)
PY
git diff
git commit -am "platform: ops-agent PR 생성 허용"
git push -u origin platform/agent-live
PR=$(./scripts/gitea.py pr-create platform/agent-live "platform: ops-agent PR 생성 허용")
./scripts/gitea.py pr-merge $PR --force
git switch main && git pull && git branch -D platform/agent-live
kubectl -n ops-agent rollout status deploy/ops-agent
```

> **토론 포인트: 에이전트가 자기 설정을 바꾸는 PR 을 연다면?**
> - `policy.py` 의 허용 경로는 `gitops/workloads/` 뿐이라 `gitops/platform/` 은 스테이징 단계에서 거부됩니다.
> - 허용 경로 자체도 `gitops/platform/ops-agent/deployment.yaml` 의 환경 변수이므로, 그것을 바꾸려면 사람이 PR 을 열어야 합니다.
> - 운영에서는 여기에 **CODEOWNERS**(`.gitea/CODEOWNERS`)를 더해 `gitops/platform/` 변경에는 플랫폼 팀 리뷰를 강제합니다.

## 확인
- [ ] ops-agent 파드 Running, watch 루프 로그 출력
- [ ] `can-i` 결과: 읽기 yes, secrets/쓰기 no
- [ ] dry-run 상태에서 장애 감지 → 조사 → `dry_run_pr` 로그
- [ ] `AGENT_DRY_RUN=false` 반영
