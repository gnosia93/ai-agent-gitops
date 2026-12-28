#!/usr/bin/env bash
# 템플릿의 placeholder(__ECR_REGISTRY__) 를 내 계정의 ECR 레지스트리 주소로 바꾼다.
set -euo pipefail
cd "$(dirname "$0")/.."

ECR_REGISTRY=$(terraform -chdir=infra output -raw ecr_registry)
files=$(grep -rl '__ECR_REGISTRY__' gitops || true)
for f in $files; do
  sed -i.bak -e "s#__ECR_REGISTRY__#${ECR_REGISTRY}#g" "$f" && rm -f "$f.bak"
done
echo "ECR_REGISTRY=${ECR_REGISTRY}"
grep -rn "newName" gitops | sed 's/^/  /'
