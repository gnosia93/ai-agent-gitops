#!/usr/bin/env bash
# 이미지 빌드 & ECR push. 태그는 IMMUTABLE 이므로 같은 태그로 두 번 push 할 수 없다.
# 사용: ./scripts/build-push.sh orders v1   |   ./scripts/build-push.sh ops v1
set -euo pipefail
cd "$(dirname "$0")/.."
NAME=${1:?orders|ops}
TAG=${2:?tag}
REGION=$(terraform -chdir=infra output -raw region)
REPO_URL=$(terraform -chdir=infra output -json ecr_repositories | python3 -c "import sys,json;print(json.load(sys.stdin)['$NAME'])")
CTX=$([ "$NAME" = "orders" ] && echo app || echo ops)
aws ecr get-login-password --region "$REGION" | docker login --username AWS --password-stdin "${REPO_URL%%/*}" >/dev/null
docker build -q --platform linux/amd64 -t "$REPO_URL:$TAG" "$CTX" >/dev/null
docker push -q "$REPO_URL:$TAG" >/dev/null
echo "pushed $REPO_URL:$TAG"
