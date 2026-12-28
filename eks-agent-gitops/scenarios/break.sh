#!/usr/bin/env bash
# GameDay 장애 주입. "동료가 실수로 병합한 PR" 을 흉내 낸다.
# 사용: ./scenarios/break.sh <1|2|3|4|5>   (GITEA_PASSWORD 필요, Gitea port-forward 중이어야 함)
#   1 config  필수 환경 변수 PAYMENT_API_URL 삭제        → CrashLoopBackOff
#   2 oom     ALLOC_MB 를 메모리 limit 보다 크게           → OOMKilled
#   3 probe   readinessProbe 경로 오타                    → 파드 NotReady, 롤아웃 정체 → Degraded
#   4 image   존재하지 않는 이미지 태그                    → ImagePullBackOff
#   5 drift   kubectl 로 env 추가 (Git 은 그대로)          → 5xx 50%. Git 에 없는 필드라 selfHeal 이 되돌리지 않음
set -euo pipefail
cd "$(dirname "$0")/.."
DIR=gitops/workloads/sample-app
N=${1:?scenario number}

if [ "$N" = 5 ]; then
  kubectl -n shop set env deploy/orders FAIL_RATE=0.5
  echo "drift 주입 완료. Argo CD 가 되돌리는지 확인해 보세요: kubectl -n argocd get app sample-app; kubectl -n shop get deploy orders -o yaml | grep -A1 FAIL_RATE"
  exit 0
fi

git switch -q main && git pull -q --ff-only
BR="chaos/s$N-$(date +%H%M%S)"
git switch -q -c "$BR"

case "$N" in
  1) python3 - "$DIR/deployment.yaml" <<'PY'
import sys; p=sys.argv[1]; L=open(p).read().splitlines(keepends=True)
i=next(i for i,l in enumerate(L) if "name: PAYMENT_API_URL" in l); del L[i:i+2]; open(p,"w").writelines(L)
PY
     MSG="refactor: payments 연동 설정을 ConfigMap 으로 이전 준비" ;;
  2) sed -i.bak 's/value: "32"/value: "400"/' "$DIR/deployment.yaml"
     MSG="perf: 기동 시 warm cache 크기 확대" ;;
  3) python3 - "$DIR/deployment.yaml" <<'PY'
import sys; p=sys.argv[1]; s=open(p).read(); open(p,"w").write(s.replace("path: /healthz","path: /health",1))
PY
     MSG="chore: health endpoint 경로 정리" ;;
  4) sed -i.bak 's/newTag: v1$/newTag: v1.1/' "$DIR/kustomization.yaml"
     MSG="release: orders v1.1" ;;
  *) echo "unknown scenario $N"; exit 1 ;;
esac
rm -f "$DIR"/*.bak

git commit -qam "$MSG"
git push -q -u origin "$BR"
PR=$(./scripts/gitea.py pr-create "$BR" "$MSG" "GameDay scenario $N")
./scripts/gitea.py pr-merge "$PR" --force >/dev/null   # 관리자 강제 병합 = "리뷰 없이 들어간 실수"
git switch -q main && git pull -q --ff-only && git branch -qD "$BR"
echo "scenario $N 병합 완료: \"$MSG\". Argo CD 가 1분 안에 반영합니다."
