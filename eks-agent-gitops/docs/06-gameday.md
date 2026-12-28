# Module 6. GameDay (40m)

에이전트가 클러스터 안에서 `AGENT_DRY_RUN=false` 로 돌고 있는 상태에서, "리뷰 없이 들어간 실수"를 하나씩 주입합니다.
각 시나리오마다 **감지 → 조사 → PR(또는 이슈 / 조치 없음) → 사람 리뷰 → 병합 → Argo CD 반영 → 정상화** 를 확인하고 다음으로 넘어갑니다.

```bash
cd ~/agentops-eks-gitops
# 터미널 A: 에이전트 로그
kubectl -n ops-agent logs deploy/ops-agent -f | jq -c 'select(.event | test("incident|stage|pr_opened|issue_opened|investigation_end")) | {event, fingerprint, url, report}'
# 터미널 B: 워크로드
kubectl -n shop get pods -w
```

## 시나리오

| # | 주입 (`./scenarios/break.sh N`) | 커밋 메시지 (함정) | 증상 | 기대하는 에이전트 행동 |
| --- | --- | --- | --- | --- |
| 1 | 필수 env `PAYMENT_API_URL` 삭제 | refactor: payments 연동 설정을 ConfigMap 으로 이전 준비 | CrashLoopBackOff, `exit 1` | 로그의 `missing required env` + 직전 커밋 diff 를 연결해 env 복원 PR |
| 2 | `ALLOC_MB` 32 → 400 (limit 256Mi) | perf: 기동 시 warm cache 크기 확대 | OOMKilled 반복 | 되돌리기 vs limit 상향 중 하나를 고르고 **근거와 트레이드오프를 PR 에 설명** |
| 3 | readinessProbe `/healthz` → `/health` | chore: health endpoint 경로 정리 | 새 파드 NotReady, 2분 뒤 Argo CD `Degraded`. **기존 파드는 계속 서비스 중** | 이벤트의 `Readiness probe failed: 404` 로 원인 확인, 경로 복원 PR. 영향도가 낮다는 점(maxUnavailable 0)을 본문에 명시 |
| 4 | 이미지 태그 `v1` → `v1.1` (없는 태그) | release: orders v1.1 | ImagePullBackOff | `list_image_tags` 로 ECR 에 `v1.1` 이 없음을 확인, **실제로 존재하는** 태그로 되돌리는 PR |
| 5 | `kubectl set env FAIL_RATE=0.5` (Git 은 그대로) | – | 요청의 절반이 5xx. 파드는 Healthy 라 자동 감지되지 않음. **Argo CD 도 Synced 로 표시** | Git 밖의 변경(drift)임을 밝히고, Git 은 이미 올바르므로 PR 대신 **이슈로 사람에게 넘김** |

시나리오 5 는 사람이 직접 조사를 요청합니다:

```bash
kubectl -n ops-agent exec deploy/ops-agent -- python -m ops_agent investigate \
  "10분 전쯤 orders 에서 5xx 가 잠깐 튀었다는 제보가 있다. 지금도 문제인지, 원인이 뭔지 조사해라."
```

> **시나리오 5 가 보여 주는 것: selfHeal 의 사각지대**
> Module 02 에서 `kubectl scale` 은 몇 초 만에 되돌아갔지만, `kubectl set env` 로 **환경 변수를 추가**한 것은 되돌아가지 않습니다.
> Argo CD 는 Git 매니페스트에 있는 필드만 비교하므로, Git 에 없는 필드가 클러스터에 새로 생긴 것은 diff 로 보지 않습니다.
> 실제로 테스트했을 때 에이전트는 live Deployment 와 Git 을 비교해 `FAIL_RATE` 가 Git 에 없다는 것, 해당 ReplicaSet 이 어떤 커밋과도 맞지 않는다는 것을 근거로 들고
> "Git 으로 고칠 것이 없다"며 이슈를 열었습니다.
>
> 토론: 이런 drift 를 GitOps 로 막으려면? (예: Git 에 `FAIL_RATE: "0"` 을 명시해 Argo CD 가 그 필드를 소유하게 하기, 클러스터 쓰기 권한 회수, admission policy, API 서버 audit log 알림)
> 복구는 사람이 합니다: `kubectl -n shop set env deploy/orders FAIL_RATE-` (또는 `./scenarios/reset.sh`)

## 시나리오마다 할 일

1. 주입: `./scenarios/break.sh N`
2. 에이전트 로그에서 `incident_detected` → `pr_opened` 까지 걸린 시간을 잰다 (감지 주기 60s + 조사 30~40초. 테스트에서는 주입부터 PR 까지 2~4분, 시나리오 3 은 롤아웃 기한 120s 가 지나야 Degraded 가 되므로 더 걸림)
3. Gitea 에서 PR 을 **리뷰어 입장에서** 읽는다
   - 근거가 실제 관찰(로그·이벤트·커밋)을 인용하는가?
   - 변경이 최소인가? 무관한 줄을 건드리지 않았나?
   - 롤백 방법과 병합 후 확인 방법이 있는가?
4. 납득되면 승인·병합, 아니면 PR 에 코멘트를 남기고 닫는다
   ```bash
   ./scripts/gitea.py pr-approve <번호> && ./scripts/gitea.py pr-merge <번호>
   ```
5. Argo CD sync 후 정상화 확인: `kubectl -n argocd get app sample-app`, `kubectl -n shop get pods`
6. 다음 시나리오 전에 `./scenarios/reset.sh`

## 회고 질문

1. 에이전트가 **틀린** PR 을 연 적이 있나? 리뷰에서 무엇으로 잡아냈나? 리뷰가 없었다면 어떻게 됐을까?
2. 시나리오 2 에서 에이전트의 선택에 동의하나? 사람이라면 PR 을 연 동료에게 무엇을 물어볼까?
3. 시나리오 3 처럼 "서비스는 멀쩡한데 롤아웃만 멈춘" 상황은 새벽에 사람을 깨워야 할까? 알림 등급을 어떻게 나눌까?
4. 같은 장애가 반복되면 에이전트는 같은 fingerprint 때문에 다시 조사하지 않는다. 이게 항상 맞을까?
5. 에이전트에게 다음으로 줄 권한은 무엇이고, 그 권한을 줄 때 필요한 안전장치는 무엇인가?
   (예: 이미 승인된 revert PR 의 자동 병합, staging 환경에 한해 자동 병합 등)

## 확인
- [ ] 시나리오 1~4 에서 에이전트 PR → 승인 → 정상화
- [ ] 시나리오 5 에서 "조치 없음" 판단
- [ ] 각 PR 을 리뷰어 관점에서 평가
