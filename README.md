# container-agent-ops

AI 에이전트(Claude on Amazon Bedrock)로 컨테이너 플랫폼을 **GitOps 방식**으로 운영하는 반나절 워크샵 2종입니다.
두 워크샵은 서로 독립적이며, 각 디렉터리가 그대로 하나의 GitOps 저장소가 됩니다.

| 워크샵 | GitOps 엔진 | Git 서버 | 에이전트 실행 위치 |
| --- | --- | --- | --- |
| [eks-agent-gitops](eks-agent-gitops/) | Argo CD (automated sync + selfHeal) | Gitea (클러스터 안, Helm) | EKS Deployment (Pod Identity, read-only RBAC) |
| [ecs-agent-gitops](ecs-agent-gitops/) | 직접 만드는 pull 방식 reconciler (EventBridge Scheduler + Fargate) | Gitea (Fargate + EFS) | ECS 서비스 (읽기 전용 Task Role) |

## 공통 원칙

- 에이전트는 **읽기만** 한다. 변경은 Git **PR** 로만 제안하고, 병합은 **사람**이 한다.
- 사람과 에이전트는 **다른 Git 신원**을 쓴다 (`workshop` / `ops-agent`). main 은 직접 push 금지 + 승인 1개 필요.
- 위험한 변경은 프롬프트가 아니라 **코드 가드레일**(`policy.py`)과 **권한**(IAM, RBAC)으로 막는다.
- 워크샵 전체가 AWS 계정 안에서 끝난다 (외부 Git 서비스 계정·API 키 불필요, Bedrock 은 IAM 으로 인증).

## 공통 구성 (각 워크샵 안에 있음)

| 모듈 | 내용 |
| --- | --- |
| 0 | AWS 작업용 EC2, 도구, Bedrock 모델 접근 |
| 1–2 | 플랫폼(Terraform) + GitOps 기본기 |
| 3 | 대화형 운영 에이전트: Claude Code + AWS MCP 서버(EKS / ECS) |
| 4 | 운영 에이전트 직접 만들기: Claude API tool use, 도구 설계, 가드레일 |
| 5 | 에이전트도 GitOps 로 배포 (켜기·쓰기 허용도 PR) |
| 6 | GameDay: 장애 5종 |
