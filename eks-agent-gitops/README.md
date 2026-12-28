# AI 에이전트 기반 EKS 운영 워크샵: GitOps

**Amazon EKS** 를 **Argo CD(GitOps)** 로 운영하고, 그 위에서 **Claude 기반 운영 에이전트**가 장애를 조사해 **Pull Request 로 수정을 제안**하는 구조를 반나절 동안 직접 만들어 봅니다.

> 핵심 원칙: **에이전트는 클러스터를 읽기만 한다. 바꾸는 방법은 Git PR 하나뿐이고, 병합은 사람이 한다.**
>
> Git 서버도 클러스터 안의 **Gitea** 를 씁니다. 외부 Git 서비스 계정 없이 워크샵 전체가 AWS 계정 안에서 끝납니다.
> GitOps 덕분에 에이전트가 한 모든 행동은 리뷰할 수 있고, 감사 기록이 남고, `git revert` 로 되돌릴 수 있습니다.

## 대상 & 사전 지식

| 항목 | 기대 수준 |
| --- | --- |
| Kubernetes | Deployment / Service / Probe / 리소스 limit 을 직접 써 본 경험 |
| AWS | IAM Role, VPC 기본, EKS 를 콘솔이나 CLI 로 다뤄 본 경험 |
| 도구 | Terraform, Git 과 PR 기반 협업, Docker 기본 |
| AI | 필요 없음. LLM 에이전트(tool use) 개념은 Module 03–04 에서 다룹니다 |

## 아키텍처

![](https://github.com/gnosia93/ai-agent-gitops/blob/main/images/eks-agent-gitops-1.jpg)

```mermaid
flowchart LR
  subgraph AWS["AWS (ap-northeast-2)"]
    BR["Amazon Bedrock<br/>Claude Opus 5.5"]
    subgraph EKS["EKS Auto Mode"]
      subgraph GITEA["Gitea (GitOps 저장소)"]
        MAIN["main (보호됨)<br/>gitops/**"]
        PR["PR ops-agent/*<br/>작성자: ops-agent"]
        PR -->|"사람 승인 · 병합"| MAIN
      end
      ARGO["Argo CD<br/>automated sync + selfHeal"]
      APP["shop/orders"]
      AG["ops-agent (watch)<br/>read-only ClusterRole<br/>Pod Identity"]
    end
  end

  MAIN -->|pull| ARGO --> APP
  AG -->|"get/list/logs (읽기만)"| APP
  AG -->|"조회"| ARGO
  AG <-->|"InvokeModel"| BR
  AG -->|"브랜치 · 커밋 · PR / Issue"| PR
  WS["작업용 EC2<br/>Claude Code + EKS MCP"] -.->|"대화형 조사 · PR"| PR
```

## 아젠다 (약 3시간 40분)

| # | 모듈 | 시간 | 핵심 주제 |
| --- | --- | --- | --- |
| 0 | [사전 준비](docs/00-setup.md) | 20m | AWS 작업용 EC2, 도구 설치, Bedrock 모델 접근 |
| 1 | [Foundation: EKS + Argo CD + Gitea](docs/01-foundation.md) | 30m | Terraform 으로 EKS Auto Mode, Argo CD, Gitea, ECR, 에이전트 IAM. 사람과 에이전트의 Git 신원 분리, main 보호 |
| 2 | [GitOps 기본기](docs/02-gitops-baseline.md) | 30m | App of Apps, PR → 승인 → 배포, selfHeal 로 drift 제거 |
| 3 | [대화형 운영 에이전트: Claude Code + EKS MCP](docs/03-interactive-agent.md) | 30m | read-only 조사, `CLAUDE.md` 운영 규칙, 권한 deny 리스트, PR 제안 |
| 4 | [운영 에이전트 만들기](docs/04-build-agent.md) | 45m | Claude API tool use, 도구 설계, 코드 가드레일, dry-run |
| 5 | [에이전트를 GitOps 로 배포하기](docs/05-agent-in-cluster.md) | 25m | Pod Identity, RBAC, watch 모드, 감사 로그, dry-run 해제를 PR 로 |
| 6 | [GameDay](docs/06-gameday.md) | 40m | 장애 5종: 감지 → 조사 → PR → 사람 승인 → Argo CD 반영 |
| - | [정리](docs/99-cleanup.md) | 10m | 리소스 삭제 |

## 저장소 구조

```
infra/                    Terraform: VPC, EKS Auto Mode, Argo CD·Gitea(Helm), ECR, 에이전트 IAM(Pod Identity)
app/                      샘플 서비스 orders (환경 변수로 장애 재현)
agent/                    운영 에이전트 (Python, Anthropic SDK on Bedrock)
  ops_agent/k8s_tools.py    클러스터·Argo CD 조회 도구 (read-only)
  ops_agent/aws_tools.py    ECR 이미지 태그 조회 (read-only)
  ops_agent/gitea_tools.py  Git 조회 + 스테이징 + PR/Issue 생성 도구
  ops_agent/policy.py       PR 전에 변경을 막는 코드 가드레일
  ops_agent/detect.py       LLM 없이 규칙으로 이상 감지
  ops_agent/runner.py       조사 세션 (tool runner 루프)
gitops/
  bootstrap/root-app.yaml   App of Apps (사람이 한 번만 apply)
  apps/                     Argo CD Application
  workloads/sample-app/     앱 매니페스트 ← 에이전트가 수정을 제안할 수 있는 유일한 범위
  platform/ops-agent/       에이전트 배포 매니페스트 (RBAC 포함)
scripts/gitea.py          Gitea 부트스트랩·PR 생성/승인/병합 헬퍼
.gitea/                   PR 템플릿
CLAUDE.md, .mcp.json, .claude/settings.json   Claude Code 대화형 에이전트 설정 (Module 03)
scenarios/                GameDay 장애 주입/복구 스크립트
```

## 비용

EKS 컨트롤 플레인, Auto Mode 노드(소형 2~3대), EBS 5GB, NAT Gateway 1개, Bedrock 토큰 비용이 발생합니다. 반나절 기준 대략 수 달러~십여 달러 수준이며, **끝나면 반드시 [정리](docs/99-cleanup.md)를 실행하세요.**
