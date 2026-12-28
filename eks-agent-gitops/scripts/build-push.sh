#!/usr/bin/env bash
# 이미지 빌드 & ECR push. 태그는 IMMUTABLE 이므로 같은 태그로 두 번 push 할 수 없다.
# 사용: ./scripts/build-push.sh sample-app v1   |   ./scripts/build-push.sh ops-agent v1
set -euo pipefail
cd "$(dirname "$0")/.."

NAME=${1:?sample-app|ops-agent}
TAG=${2:?tag}
REGION=$(terraform -chdir=infra output -raw region)
REPO_URL=$(terraform -chdir=infra output -json ecr_repositories | python3 -c "import sys,json;print(json.load(sys.stdin)['$NAME'])")
CTX=$([ "$NAME" = "sample-app" ] && echo app || echo agent)

aws ecr get-login-password --region "$REGION" | docker login --username AWS --password-stdin "${REPO_URL%%/*}"
docker build --platform linux/amd64 -t "$REPO_URL:$TAG" "$CTX"
docker push "$REPO_URL:$TAG"
echo "pushed $REPO_URL:$TAG"
