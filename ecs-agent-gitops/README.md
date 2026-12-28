# AI 에이전트 기반 ECS 운영 워크샵: GitOps

**Amazon ECS(Fargate)** 를 **GitOps** 로 운영하고, 그 위에서 **Claude 기반 운영 에이전트**가 장애를 조사해 **Pull Request 로 수정을 제안**하는 구조를 반나절 동안 직접 만들어 봅니다.

> 핵심 원칙: **에이전트는 AWS 를 읽기만 한다. 바꾸는 방법은 Git PR 하나뿐이고, 병합은 사람이 한다.**
>
> ECS 에는 Argo CD 같은 GitOps 도구가 없습니다. 이 워크샵에서는 **pull 방식 reconciler** 를 직접 만들어 씁니다
> (EventBridge Scheduler 가 1분마다 Fargate 태스크로 실행 → Git 을 읽어 ECS 에 반영). Git 서버도 VPC 안의 **Gitea** 를 써서 워크샵 전체가 AWS 계정 안에서 끝납니다.

## 대상 & 사전 지식

| 항목 | 기대 수준 |
| --- | --- |
| ECS | Task Definition / Service / Fargate 로 서비스를 배포해 본 경험 |
| AWS | IAM Role, VPC, ALB 기본 |
| 도구 | Terraform, Git 과 PR 기반 협업, Docker 기본 |
| AI | 필요 없음. LLM 에이전트(tool use) 개념은 Module 03–04 에서 다룹니다 |

## 아키텍처

```mermaid
flowchart LR
  subgraph AWS["AWS (ap-northeast-2)"]
    BR["Amazon Bedrock<br/>Claude Opus 5.5"]
    SCH["EventBridge Scheduler<br/>rate(1 minute)"]
    subgraph VPC
      subgraph ECS["ECS cluster agentops-ecs (Fargate)"]
        GITEA["Gitea + EFS<br/>gitea.agentops.local"]
        REC["reconciler 태스크<br/>Git → ECS"]
        ORD["orders 서비스<br/>circuit breaker"]
        AG["ops-agent 서비스 (watch)<br/>읽기 전용 Task Role"]
      end
      ALB["ALB :80"]
    end
    SSM["SSM Parameter Store<br/>/agentops-ecs/* (플랫폼 값)"]
  end

  SCH --> REC
  REC -->|"main 의 deploy/*/service.yaml"| GITEA
  REC -->|"이름 → ARN"| SSM
  REC -->|"RegisterTaskDefinition · Create/UpdateService"| ORD
  ALB --> ORD
  AG -->|"Describe · 로그 · 타깃 헬스 (읽기만)"| ORD
  AG <-->|InvokeModel| BR
  AG -->|"PR / Issue (ops-agent 계정)"| GITEA
  WS["작업용 EC2<br/>Claude Code + ECS MCP"] -.->|"SSM 터널 · PR"| GITEA
```

| 구성 요소 | 누가 바꾸나 | 어떻게 |
| --- | --- | --- |
| VPC, ALB, ECS 클러스터, IAM, Gitea, reconciler 스케줄 | 플랫폼 팀 | Terraform (`infra/`) |
| 서비스 desired state (이미지, cpu/memory, 개수, 환경 변수) | 앱 팀 · 에이전트(제안만) | Git PR (`deploy/<서비스>/service.yaml`) → reconciler |
| ECS 실제 상태 | reconciler 만 | Git 과 다르면 Git 쪽으로 맞춤 (drift 제거) |

## 아젠다 (약 3시간 40분)

| # | 모듈 | 시간 | 핵심 주제 |
| --- | --- | --- | --- |
| 0 | [사전 준비](docs/00-setup.md) | 20m | AWS 작업용 EC2, 도구 설치, Bedrock 모델 접근 |
| 1 | [Foundation: ECS + Gitea + reconciler](docs/01-foundation.md) | 35m | Terraform, Gitea 부트스트랩, 사람·에이전트 Git 신원 분리, main 보호, reconciler 켜기 |
| 2 | [ECS 를 위한 GitOps](docs/02-gitops-for-ecs.md) | 30m | service.yaml → reconciler → ECS, drift 제거, circuit breaker 와 "Failed" 상태 |
| 3 | [대화형 운영 에이전트: Claude Code + ECS MCP](docs/03-interactive-agent.md) | 25m | read-only 조사, `CLAUDE.md`, 권한 deny 리스트, PR 제안 |
| 4 | [운영 에이전트 만들기](docs/04-build-agent.md) | 45m | Claude API tool use, ECS 조사 도구 설계, 코드 가드레일, dry-run |
| 5 | [에이전트를 GitOps 로 배포하기](docs/05-agent-on-ecs.md) | 25m | 에이전트도 service.yaml 로, 읽기 전용 Task Role, dry-run 해제를 PR 로 |
| 6 | [GameDay](docs/06-gameday.md) | 40m | 장애 5종: 감지 → 조사 → PR → 사람 승인 → reconciler 반영 |
| - | [정리](docs/99-cleanup.md) | 10m | 리소스 삭제 |

## 저장소 구조

```
infra/                    Terraform: VPC, ECS, ALB, ECR, Gitea(Fargate+EFS), IAM, reconciler 스케줄, SSM 플랫폼 값
app/                      샘플 서비스 orders (환경 변수로 장애 재현)
ops/                      reconciler 와 운영 에이전트 (한 이미지, 다른 command)
  reconciler/               Git → ECS pull 방식 reconciler (plan / apply)
  ops_agent/ecs_tools.py    ECS·로그·타깃 헬스·메트릭·ECR·GitOps 상태 조회 도구 (read-only)
  ops_agent/gitea_tools.py  Git 조회 + 스테이징 + PR/Issue 생성 도구
  ops_agent/policy.py       PR 전에 변경을 막는 코드 가드레일
  ops_agent/detect.py       LLM 없이 규칙으로 이상 감지
  ops_agent/runner.py       조사 세션 (tool runner 루프)
deploy/
  orders/service.yaml       앱 desired state ← 에이전트가 수정을 제안할 수 있는 유일한 범위
  ops-agent/service.yaml    에이전트 자신의 desired state
scripts/                  gitea.py (부트스트랩·PR 헬퍼), gitea-tunnel.sh (SSM 터널), 빌드 스크립트
CLAUDE.md, .mcp.json, .claude/settings.json   Claude Code 대화형 에이전트 설정 (Module 03)
scenarios/                GameDay 장애 주입/복구 스크립트
```

## 비용

Fargate 태스크(Gitea, orders 2개, 에이전트, 1분마다 뜨는 reconciler), ALB, NAT Gateway 1개, EFS, Bedrock 토큰 비용이 발생합니다. 반나절 기준 수 달러 수준이며, **끝나면 반드시 [정리](docs/99-cleanup.md)를 실행하세요.**
