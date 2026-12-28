#!/usr/bin/env bash
# Gitea(Fargate 태스크)로 SSM 포트 포워딩을 연다: localhost:3000 → gitea:3000
# Gitea 는 인터넷에 노출되지 않는다. ECS Exec 이 켜진 태스크에 Session Manager 로 붙는다.
# 사용: ./scripts/gitea-tunnel.sh &     (session-manager-plugin 필요)
set -euo pipefail
cd "$(dirname "$0")/.."
REGION=$(terraform -chdir=infra output -raw region)
CLUSTER=$(terraform -chdir=infra output -raw cluster)
TASK=$(aws ecs list-tasks --region "$REGION" --cluster "$CLUSTER" --service-name gitea --desired-status RUNNING --query 'taskArns[0]' --output text)
[ "$TASK" = "None" ] && { echo "gitea 태스크가 없습니다"; exit 1; }
RID=$(aws ecs describe-tasks --region "$REGION" --cluster "$CLUSTER" --tasks "$TASK" \
  --query 'tasks[0].containers[?name==`gitea`].runtimeId | [0]' --output text)
exec aws ssm start-session --region "$REGION" --target "ecs:${CLUSTER}_${TASK##*/}_${RID}" \
  --document-name AWS-StartPortForwardingSession --parameters '{"portNumber":["3000"],"localPortNumber":["3000"]}'
