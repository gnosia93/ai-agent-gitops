#!/usr/bin/env bash
# GameDay 장애 주입. "리뷰 없이 병합된 실수" 를 흉내 낸다.  (GITEA_PASSWORD 필요, Gitea 터널이 열려 있어야 함)
# 사용: ./scenarios/break.sh <1|2|3|4|5>
#   1 config  필수 환경 변수 PAYMENT_API_URL 삭제     → 태스크 exit 1, circuit breaker 롤백
#   2 oom     ALLOC_MB 를 메모리(512MiB) 보다 크게      → OutOfMemoryError, 롤백
#   3 health  앱의 HEALTH_PATH 를 /health 로 변경       → ALB 헬스체크(/healthz) 404, 롤백
#   4 image   존재하지 않는 이미지 태그                 → CannotPullContainerError, 롤백
#   5 drift   aws ecs update-service 로 직접 수정       → reconciler 가 Git 상태로 되돌림
set -euo pipefail
cd "$(dirname "$0")/.."
F=deploy/orders/service.yaml
N=${1:?scenario number}

if [ "$N" = 5 ]; then
  aws ecs update-service --cluster "$(terraform -chdir=infra output -raw cluster)" --service orders --desired-count 5 \
    --query 'service.desiredCount' --output text
  echo "drift 주입 완료. 1~2분 안에 reconciler 가 desiredCount 를 Git 값(2)으로 되돌립니다."
  exit 0
fi

git switch -q main && git pull -q --ff-only
BR="chaos/s$N-$(date +%H%M%S)"
git switch -q -c "$BR"
case "$N" in
  1) sed -i.bak '/PAYMENT_API_URL:/d' "$F"
     MSG="refactor: payments 연동 설정을 Secrets Manager 로 이전 준비" ;;
  2) sed -i.bak 's/ALLOC_MB: "32"/ALLOC_MB: "600"/' "$F"
     MSG="perf: 기동 시 warm cache 크기 확대" ;;
  3) sed -i.bak 's/^    VERSION: \(.*\)$/    VERSION: \1\n    HEALTH_PATH: \/health/' "$F"
     MSG="chore: health endpoint 경로 정리" ;;
  4) sed -i.bak 's/orders:v1$/orders:v1.1/' "$F"
     MSG="release: orders v1.1" ;;
  *) echo "unknown scenario $N"; exit 1 ;;
esac
rm -f "$F.bak"
git commit -qam "$MSG"
git push -q -u origin "$BR" 2>&1 | grep -v '^remote' || true
PR=$(./scripts/gitea.py pr-create "$BR" "$MSG" "GameDay scenario $N")
./scripts/gitea.py pr-merge "$PR" --force >/dev/null   # 관리자 강제 병합 = "리뷰 없이 들어간 실수"
git switch -q main && git pull -q --ff-only && git branch -qD "$BR"
echo "scenario $N 병합 완료: \"$MSG\". reconciler 가 1~2분 안에 배포를 시작합니다."
