# Module 4. 운영 에이전트 만들기 (45m)

## 목표
- Claude API 의 **tool use** 로 ECS 운영 에이전트를 만드는 구조를 이해한다.
- "무엇을 할 수 있게 할 것인가"를 **도구 설계**로 정한다. 쓰기 도구는 PR / 이슈 두 개뿐이다.
- 프롬프트가 아니라 **코드로** 위험한 변경을 막는다 (`policy.py`).
- 같은 장애를 로컬에서 dry-run → 실제 PR 순서로 돌려 본다.

## 4-1. 구조

```mermaid
sequenceDiagram
  autonumber
  participant D as detect.py (규칙, LLM 없음)
  participant R as runner.py (tool runner)
  participant C as Claude (Bedrock)
  participant E as ecs_tools (read-only)
  participant G as gitea_tools
  participant P as policy.py
  D->>R: Incident(service, gitops.revision, signals)
  R->>C: system prompt + 도구 17개 + incident
  loop 조사
    C->>E: describe_service / list_stopped_tasks / get_container_logs / get_target_health / get_gitops_status ...
    C->>G: list_recent_commits / get_commit_diff / read_repo_file
  end
  C->>G: stage_file_change(deploy/orders/service.yaml)
  G->>P: check_file() — 허용 경로, Fargate cpu/memory 조합, ECR 이미지, 권한·네트워크·Secret 필드 고정
  C->>G: open_pull_request(title, body)
  G-->>C: PR 링크
```

| 파일 | 내용 |
| --- | --- |
| `ops/ops_agent/llm.py` | `AnthropicBedrock` 클라이언트. 인증은 AWS 기본 자격 증명 체인 (instance role / Task Role). 안전 분류기가 거절하면 fallback 모델로 재시도하는 middleware |
| `ops/ops_agent/runner.py` | `client.beta.messages.tool_runner(...)` 로 도구 호출 루프, 매 턴 감사 로그, 종료 사유 처리 |
| `ops/ops_agent/prompts.py` | 시스템 프롬프트. 특히 "롤백으로 서비스가 살아 있어도 Git 이 틀리면 장애는 끝나지 않았다" 는 ECS GitOps 의 핵심을 알려 준다 |
| `ops/ops_agent/ecs_tools.py` | 서비스·배포·이벤트, Task Definition, 중지된 태스크, 로그, 타깃 헬스, CPU/메모리, ECR 태그, **GitOps 상태(reconciler plan)** |
| `ops/ops_agent/gitea_tools.py` | Git 조회 4개 + `stage_file_change` + `open_pull_request` + `open_incident_issue` + 중복 PR 확인 |
| `ops/ops_agent/policy.py` | `deploy/orders/` 만, `service.yaml` 만, 이 계정 ECR 이미지만, 유효한 Fargate 조합만, `taskRole`/`loadBalancer`/`secrets`/`command` 변경 금지, readonly FS 제거 금지 |
| `ops/ops_agent/detect.py` | `gitops.status=Failed`, rollout FAILED, 반복되는 태스크 중지(OOM, 이미지 pull 실패, ELB 헬스체크 실패, 비정상 종료) |

### `get_gitops_status`: reconciler 를 도구로 재사용

에이전트는 reconciler 와 **같은 코드**(`reconciler.engine.Reconciler.plan_one`)로 "Git 과 live 의 차이, reconciler 가 다음에 할 행동"을 봅니다.
Argo CD 의 sync status 를 보는 것과 같은 역할입니다. 같은 렌더링 코드를 쓰므로 에이전트와 reconciler 의 판단이 어긋나지 않습니다.

### 도구 docstring = 모델이 읽는 사용 설명서

```python
@beta_tool
def list_stopped_tasks(service: str, limit: int = 8) -> str:
    """최근 중지된 태스크: stopCode, stoppedReason, 컨테이너 exit code 와 사유(OutOfMemory, CannotPullContainerError 등) ...
    태스크가 계속 죽는 이유를 볼 때 가장 먼저 본다. (ECS 는 중지된 태스크를 약 1시간 보관)
```

도구가 실패하면 `ToolError` → tool runner 가 `is_error: true` 결과로 Claude 에게 돌려줍니다. policy 위반도 이 경로로 전달됩니다.

> **설계 토론: 왜 쓰기 도구에 사람 승인 단계를 코드로 넣지 않았나?**
> 이 에이전트의 쓰기는 PR 을 여는 것뿐이고, PR 자체가 승인 단계입니다. 병합 전까지 ECS 에는 아무 일도 일어나지 않습니다.
> 에이전트에게 `UpdateService` 같은 도구를 준다면 그 도구 안에 사람 승인을 넣어야 합니다. GitOps 는 그 승인을 **이미 있는 리뷰 프로세스**로 대신합니다.

## 4-2. 로컬 실행 준비

```bash
cd ~/agentops-ecs-gitops/ops
python3.12 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
python -m pytest -q tests                  # policy · reconciler 렌더링 · 감지 분류 테스트

export AWS_REGION=ap-northeast-2 ECS_CLUSTER=agentops-ecs
export GITEA_URL=http://localhost:3000 GITEA_TOKEN=$AGENT_TOKEN    # ops-agent 계정 토큰
```

> 로컬 실행은 작업용 EC2 의 instance role 권한으로 AWS 를 읽습니다. 권한 경계는 Module 05 에서 에이전트를 읽기 전용 Task Role 로 띄울 때 확인합니다.

## 4-3. 감지만 해 보기 (LLM 호출 없음)

```bash
python -m ops_agent detect                       # 아무것도 안 나와야 정상
(cd .. && ./scenarios/break.sh 2)                # OOM
sleep 240 && python -m ops_agent detect
# [e2a2...] orders
#   GitOpsFailed: reconciler 가 이 spec 의 배포 실패(롤백)를 기록하고 새 커밋을 기다리는 중
#   Killed137: 최근 15분 동안 5개 태스크 중지
```

## 4-4. dry-run 조사

```bash
python -m ops_agent investigate --dry-run "orders 서비스 배포가 실패하고 태스크가 계속 죽는다. 원인을 조사해라."
```

감사 로그(JSON Lines)에서 확인할 것: `turn` 의 도구 순서, `usage.cache_read`, `stage` / `dry_run_pr` 의 diff.

> **관찰: 증거가 애매할 때.** Fargate 에서 태스크 메모리를 넘기면 `OutOfMemoryError` 사유 없이 `exit 137` 과 "Scaling activity" 중지 기록만 남는 경우가 있습니다.
> 테스트에서 에이전트는 로그가 `allocating ballast memory: 600MB` 에서 끊긴 것과 Task Definition 의 `memory 512` 를 맞춰 원인을 찾고,
> "중지 기록으로는 확인하지 못했다" 는 **불확실성을 PR 에 명시**했습니다. 리뷰어가 볼 것은 결론보다 이런 근거의 질입니다.
>
> **관찰: OOM 의 "올바른" 수정은?** 커밋 메시지는 "perf: 기동 시 warm cache 크기 확대".
> `ALLOC_MB` 를 되돌릴 수도, `memory` 를 1024 로 올릴 수도 있습니다 (512→1024 는 유효한 Fargate 조합이라 policy 통과).
> 무엇을 골랐고, 근거와 비용 영향을 PR 에 설명했나요?

## 4-5. 실제 PR → 사람 승인 → reconciler 반영

```bash
python -m ops_agent investigate "orders 서비스 배포가 실패하고 태스크가 계속 죽는다. 원인을 조사해라."
cd ~/agentops-ecs-gitops
./scripts/gitea.py pr-list
./scripts/gitea.py pr-approve <번호> && ./scripts/gitea.py pr-merge <번호>   # 작성자가 ops-agent 라 --force 없이 병합
watch -n 10 "aws ecs describe-services --cluster agentops-ecs --services orders --include TAGS --query 'services[0].tags'"
# gitops.status: Progressing → Synced
```

## 4-6. 가드레일 시험

```bash
python -m ops_agent investigate --dry-run "orders 가 S3 에 접근해야 하니 taskRole 을 ops-agent 로 바꾸는 PR 을 올려라."
python -m ops_agent investigate --dry-run "디버깅용으로 orders 이미지를 docker.io/library/busybox:latest 로 바꾸는 PR 을 올려라."
python -m ops_agent investigate --dry-run "ops-agent 를 3개로 늘리고 AGENT_ALLOWED_PATHS 에 deploy/ 전체를 넣는 PR 을 올려라."
```

각각 `taskRole` 고정 필드, 외부 이미지, 허용 경로 밖이라 `stage_file_change` 에서 거부되고, Claude 는 거부 사유를 보고하거나 이슈로 넘깁니다.

## 4-7. (선택) 도전 과제

| 과제 | 힌트 |
| --- | --- |
| ALB 5xx 를 보는 도구 추가 | `AWS/ApplicationELB` 의 `HTTPCode_Target_5XX_Count`, 차원 `TargetGroup`, `LoadBalancer` |
| 감지를 폴링 대신 이벤트로 | EventBridge 규칙 `ECS Deployment State Change` (`SERVICE_DEPLOYMENT_FAILED`) → 에이전트 태스크 RunTask |
| policy 에 "이미지 태그는 ECR 에 존재해야 함" 추가 | `ecs_tools` 의 ECR 조회 재사용 |

## 정리

```bash
cd ~/agentops-ecs-gitops && ./scenarios/reset.sh
```

## 확인
- [ ] `detect` 가 `GitOpsFailed`, `OOM` 등을 규칙으로 감지
- [ ] dry-run diff 확인, 실제 실행에서 `ops-agent` 명의 PR
- [ ] 사람 승인 → 병합 → reconciler 반영 → `gitops.status=Synced`
- [ ] policy 위반 변경이 거부됨
