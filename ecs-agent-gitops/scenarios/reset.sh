#!/usr/bin/env bash
# deploy/orders 를 'baseline' 태그 상태로 되돌리고, 열린 에이전트 PR/이슈를 정리한다.
set -euo pipefail
cd "$(dirname "$0")/.."
DIR=deploy/orders
./scripts/gitea.py cleanup-agent
git switch -q main && git pull -q --ff-only
git checkout baseline -- "$DIR"
if git diff --cached --quiet; then
  echo "이미 baseline 상태입니다."; exit 0
fi
BR="chaos/reset-$(date +%H%M%S)"
git switch -q -c "$BR"
git commit -qm "chore: GameDay reset to baseline"
git push -q -u origin "$BR" 2>&1 | grep -v '^remote' || true
PR=$(./scripts/gitea.py pr-create "$BR" "chore: GameDay reset" "reset")
./scripts/gitea.py pr-merge "$PR" --force >/dev/null
git switch -q main && git pull -q --ff-only && git branch -qD "$BR"
echo "reset 완료"
