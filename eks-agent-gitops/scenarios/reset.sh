#!/usr/bin/env bash
# sample-app 매니페스트를 Module 02 에서 만든 'baseline' 태그 상태로 되돌리고, 열린 에이전트 PR/이슈를 정리한다.
set -euo pipefail
cd "$(dirname "$0")/.."
DIR=gitops/workloads/sample-app

./scripts/gitea.py cleanup-agent
# 시나리오 5 drift(Git 밖에서 추가된 env) 제거: selfHeal 이 되돌리지 않는 종류라 사람이 지운다
kubectl -n shop set env deploy/orders FAIL_RATE- >/dev/null 2>&1 || true
git switch -q main && git pull -q --ff-only
git checkout baseline -- "$DIR"
if git diff --cached --quiet; then
  echo "이미 baseline 상태입니다."; exit 0
fi
BR="chaos/reset-$(date +%H%M%S)"
git switch -q -c "$BR"
git commit -qm "chore: GameDay reset to baseline"
git push -q -u origin "$BR"
PR=$(./scripts/gitea.py pr-create "$BR" "chore: GameDay reset" "reset")
./scripts/gitea.py pr-merge "$PR" --force >/dev/null
git switch -q main && git pull -q --ff-only && git branch -qD "$BR"
echo "reset 완료"
