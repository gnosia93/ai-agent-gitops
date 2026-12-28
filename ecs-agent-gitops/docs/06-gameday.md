# Module 6. GameDay (40m)

에이전트가 ECS 서비스로 `AGENT_DRY_RUN=false` 상태에서 돌고 있을 때, "리뷰 없이 들어간 실수"를 하나씩 주입합니다.
각 시나리오마다 **배포 실패 → 롤백 → 감지 → 조사 → PR(또는 이슈 / 조치 없음) → 사람 리뷰 → 병합 → reconciler 반영 → `gitops.status=Synced`** 를 확인합니다.

```bash
cd ~/agentops-ecs-gitops
# 터미널 A: 에이전트 로그
aws logs tail /agentops-ecs/services --log-stream-name-prefix ops-agent --follow --format short \
  | grep -E 'incident_detected|stage|pr_opened|issue_opened|investigation_end'
# 터미널 B: 서비스 상태
watch -n 10 "aws ecs describe-services --cluster agentops-ecs --services orders --include TAGS \
  --query 'services[0].{running:runningCount,deployments:deployments[].[status,rolloutState,taskDefinition],status:tags[?key==\`gitops.status\`].value|[0]}' --output yaml"
```

## 시나리오

| # | 주입 (`./scenarios/break.sh N`) | 커밋 메시지 (함정) | 증상 | 기대하는 에이전트 행동 |
| --- | --- | --- | --- | --- |
| 1 | 필수 env `PAYMENT_API_URL` 삭제 | refactor: payments 연동 설정을 Secrets Manager 로 이전 준비 | 태스크 exit 1 → circuit breaker 롤백 → `Failed` | 로그의 `missing required env` + 직전 커밋으로 env 복원 PR |
| 2 | `ALLOC_MB` 32 → 600 (memory 512) | perf: 기동 시 warm cache 크기 확대 | `OutOfMemoryError` exit 137 → 롤백 | 되돌리기 vs memory 1024 중 선택, **근거와 비용 영향을 PR 에 설명** |
| 3 | `HEALTH_PATH: /health` 추가 | chore: health endpoint 경로 정리 | 앱은 뜨지만 ALB `/healthz` 가 404 → `Task failed ELB health checks` → 롤백 | `get_target_health` 로 `Health checks failed with these codes: [404]` 확인, env 제거 PR. Target Group 은 플랫폼 소관이라 바꾸지 않음 |
| 4 | 이미지 `v1` → `v1.1` (없는 태그) | release: orders v1.1 | `CannotPullContainerError` → 롤백 | `list_image_tags` 로 `v1.1` 부재 확인, **존재하는** 태그로 되돌리는 PR |
| 5 | `aws ecs update-service --desired-count 5` (Git 그대로) | – | 다음 reconcile 주기(1분 안팎)에 2 로 복구. Task Definition 은 그대로라 태스크 교체 없음 | 직접 물어보면 Git 과 live 가 일치하고 이미 복구됨 → **조치 없음**. 누가 바꿨는지는 CloudTrail 확인을 권고 |

시나리오 5 는 사람이 직접 조사를 요청합니다 (작업용 EC2 에서):

```bash
cd ~/agentops-ecs-gitops/ops && . .venv/bin/activate
python -m ops_agent investigate "조금 전 orders 태스크 수가 갑자기 5개로 늘었다가 줄었다는 제보가 있다. 지금도 문제인지, 원인이 뭔지 조사해라."
```

## 시나리오마다 할 일

1. 주입: `./scenarios/break.sh N`
2. 타임라인을 기록한다: 병합 → reconciler 배포 시작(1~2분) → 태스크 실패 반복 → `incident_detected` → `pr_opened`(+30~60초) → 승인·병합 → `Synced`(+1분)
   테스트 측정값: 주입부터 에이전트 PR 까지 시나리오 1 = 253초, 3 = 287초, 4 = 341초. 중지된 태스크 신호(Crash, ELBHealthCheck, ImagePull)가 롤백 완료(`Failed`)보다 먼저 잡혀서 롤백 전에 PR 이 열리기도 합니다
3. Gitea 에서 PR 을 **리뷰어 입장에서** 읽는다
   - 근거가 실제 관찰(중지 사유·로그·이벤트·커밋)을 인용하는가?
   - 변경이 최소인가? 무관한 필드를 건드리지 않았나?
   - 롤백 방법과 병합 후 확인 방법이 있는가?
4. 납득되면 승인·병합: `./scripts/gitea.py pr-approve <번호> && ./scripts/gitea.py pr-merge <번호>`
5. reconciler 가 새 spec 을 배포하고 `gitops.status=Synced` 가 되는지 확인
6. 다음 시나리오 전에 `./scenarios/reset.sh`

## 회고 질문

1. ECS circuit breaker 가 이미 롤백했는데 왜 사람이 PR 을 승인해야 끝날까? 롤백만으로 끝냈다면 다음 배포 때 무슨 일이 생길까?
2. EKS(Argo CD)와 비교해 감지까지 오래 걸린 이유는? (롤백이 끝나야 `Failed` 가 됨) 더 빨리 감지하려면? (EventBridge `SERVICE_DEPLOYMENT_FAILED`, ALB 5xx 알람)
3. 시나리오 2 에서 에이전트의 선택에 동의하나? memory 를 올리는 PR 이라면 비용 영향은 누가 판단해야 할까?
4. 에이전트에게 다음으로 줄 권한은 무엇이고, 그때 필요한 안전장치는? (예: "되돌리기(revert) PR 은 자동 병합" 은 안전할까?)

## 확인
- [ ] 시나리오 1~4 에서 에이전트 PR → 승인 → `Synced`
- [ ] 시나리오 5 에서 "조치 없음" 판단
- [ ] 각 PR 을 리뷰어 관점에서 평가
