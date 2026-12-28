# 운영 규칙 (Claude Code 대화형 운영 에이전트용)

이 저장소는 EKS 클러스터 `agentops-eks` 의 GitOps 저장소다. 원격 저장소는 클러스터 안의 Gitea(`origin`)이고, Argo CD 가 `gitops/` 를 클러스터에 동기화한다.

## 절대 규칙
- 클러스터를 직접 바꾸지 않는다. `kubectl apply/edit/patch/scale/set/delete`, `argocd app sync`, EKS MCP 의 쓰기 도구를 쓰지 않는다.
  (어차피 `.claude/settings.json` 에서 막혀 있고, Argo CD selfHeal 이 되돌린다.)
- 변경은 `ops/<짧은-설명>` 브랜치 → 커밋 → `git push -u origin <브랜치>` → `./scripts/gitea.py pr-create <브랜치> "<제목>" "<본문>"` 으로만 제안한다.
  `main` 에 직접 push 하거나 PR 을 승인·병합(`pr-approve`, `pr-merge`)하지 않는다. 승인과 병합은 사람이 한다.
- Secret 값을 출력하거나 커밋하지 않는다.

## 조사 순서 (권장)
1. Argo CD 앱 상태: `kubectl -n argocd get applications` → 문제 앱의 sync/health, 배포된 revision
2. 롤아웃·파드: `kubectl -n <ns> get deploy,rs,pods`, `kubectl describe`
3. 이벤트와 로그: `kubectl get events --sort-by=.lastTimestamp`, `kubectl logs --previous`
4. 무엇이 바뀌었나: `git log -p -- gitops/workloads/<앱>` 과 Argo CD 가 배포한 revision 비교

## 저장소 구조
- `gitops/apps/` — Argo CD Application (플랫폼 팀 소유, 에이전트 수정 금지)
- `gitops/workloads/<앱>/` — 앱 매니페스트 (Kustomize). 수정 가능한 범위
- `gitops/platform/` — 운영 에이전트 등 플랫폼 컴포넌트 (수정 금지)

## PR 본문
증상 / 근거(관찰한 이벤트·로그·커밋 인용) / 근본 원인 / 변경 내용 / 위험도·롤백 / 병합 후 확인 방법
