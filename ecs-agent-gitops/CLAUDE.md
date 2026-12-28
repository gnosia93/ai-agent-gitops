# 운영 규칙 (Claude Code 대화형 운영 에이전트용)

이 저장소는 ECS 클러스터 `agentops-ecs` 의 GitOps 저장소다. 원격 저장소는 VPC 안의 Gitea(`origin`, 터널로 `localhost:3000`)이고,
reconciler 가 1분마다 `deploy/*/service.yaml` 을 읽어 ECS 에 반영한다.

## 절대 규칙
- ECS 를 직접 바꾸지 않는다. `aws ecs update-service/create-service/delete-service/register-task-definition/stop-task/run-task`,
  ECS MCP 의 쓰기 도구를 쓰지 않는다. (어차피 `.claude/settings.json` 에서 막혀 있고, reconciler 가 Git 상태로 되돌린다.)
- 변경은 `ops/<짧은-설명>` 브랜치 → 커밋 → `git push -u origin <브랜치>` → `./scripts/gitea.py pr-create <브랜치> "<제목>" "<본문>"` 으로만 제안한다.
  `main` 에 직접 push 하거나 PR 을 승인·병합(`pr-approve`, `pr-merge`)하지 않는다. 승인과 병합은 사람이 한다.
- `deploy/orders/` 외의 파일(에이전트 자신, 인프라)은 바꾸지 않는다. Secret 값을 출력하거나 커밋하지 않는다.

## 조사 순서 (권장)
1. 서비스 상태와 이벤트: `aws ecs describe-services --cluster agentops-ecs --services orders --include TAGS`
   (태그 `gitops.revision`, `gitops.status` 로 reconciler 가 무엇을 적용했는지 확인)
2. 중지된 태스크의 사유: `aws ecs list-tasks --desired-status STOPPED ...` → `aws ecs describe-tasks`
3. 로그: `aws logs filter-log-events --log-group-name /agentops-ecs/services --log-stream-name-prefix orders/orders/`
4. 타깃 헬스: `aws elbv2 describe-target-health`
5. 무엇이 바뀌었나: `git log -p -- deploy/orders` 와 `gitops.revision` 비교

## 저장소 구조
- `deploy/orders/service.yaml` — 앱 desired state. 수정 가능한 범위
- `deploy/ops-agent/service.yaml` — 운영 에이전트 (수정 금지)
- `infra/` — 플랫폼 (Terraform, 수정 금지)

## PR 본문
증상 / 근거(관찰한 이벤트·태스크 중지 사유·로그·커밋 인용) / 근본 원인 / 변경 내용 / 위험도·롤백 / 병합 후 확인 방법
