# Module 3. 대화형 운영 에이전트: Claude Code + ECS MCP (25m)

## 목표
- 운영자가 터미널에서 **Claude Code** 와 대화하며 ECS 장애를 조사하고, 수정은 PR 로 제안받는다.
- 에이전트의 행동 범위를 **세 겹**으로 제한한다: `CLAUDE.md`(운영 규칙) · `.claude/settings.json`(도구 권한) · MCP 서버 read-only 모드.

## 3-1. 구성 살펴보기

| 파일 | 역할 |
| --- | --- |
| `CLAUDE.md` | 이 저장소의 운영 규칙과 조사 순서 (서비스 이벤트 → 중지된 태스크 → 로그 → 타깃 헬스 → 커밋) |
| `.claude/settings.json` | `aws ecs describe-*/list-*`, 로그·타깃 헬스 조회, `pr-create` 는 허용. `aws ecs update-service/run-task/...`, `aws iam`, `terraform apply`, `pr-approve/pr-merge`, main push 는 **거부** |
| `.mcp.json` | [awslabs ECS MCP Server](https://github.com/awslabs/mcp). `ALLOW_WRITE=false` 로 read-only, 로그 조회를 위해 `ALLOW_SENSITIVE_DATA=true`. 쓰기 계열 도구(`delete_app` 등)는 `settings.json` 에서도 deny |

> **ECS MCP 서버 버전 메모 (2026-12 기준):** 실행 파일 이름이 `ecs-mcp-server` 라 `uvx --from awslabs.ecs-mcp-server@latest ecs-mcp-server` 로 띄웁니다.
> 최신 릴리스는 최신 FastMCP 와 호환되지 않아 기동에 실패하므로 `--with "fastmcp==3.2.*"` 로 고정해 두었습니다. `/mcp` 에서 `failed` 가 보이면 `uvx --from awslabs.ecs-mcp-server@latest --with "fastmcp==3.2.*" ecs-mcp-server` 를 직접 실행해 오류를 확인하세요.

> `CLAUDE.md` 는 모델이 읽는 **지침**이고, `settings.json` 의 deny 는 Claude Code 가 집행하는 **규칙**입니다. 지침이 있어야 처음부터 올바른 경로(PR)를 고르고, 규칙이 있어야 지침을 어겨도 실행되지 않습니다.

## 3-2. 시작

Gitea 터널이 살아 있고 `GITEA_PASSWORD` 가 export 된 셸에서:

```bash
cd ~/agentops-ecs-gitops
claude
```

처음 실행하면 이 폴더를 신뢰하겠냐고 묻습니다. **Yes** 를 골라야 `.claude/settings.json` 의 allow 규칙이 적용됩니다 (deny 는 항상 적용). ECS MCP 서버 사용도 허용합니다.

```
/mcp
/permissions
```

워밍업:

```
agentops-ecs 클러스터 서비스 상태를 점검해 줘. 서비스별 배포 상태, 최근 이벤트, gitops 태그 위주로.
```

## 3-3. 장애 하나 조사시키기

다른 터미널에서:

```bash
cd ~/agentops-ecs-gitops && ./scenarios/break.sh 1
```

3~5분 뒤(배포 실패 → circuit breaker 롤백까지) Claude Code 에게:

```
orders 서비스 배포가 실패했다는 알람이 왔어. 원인 찾고, 고칠 수 있으면 PR 올려 줘.
```

관찰 포인트:
- 중지된 태스크의 `exitCode 1` 과 로그의 `missing required env PAYMENT_API_URL` 을 찾는가?
- 서비스 이벤트의 "rolling back" 과 태그 `gitops.status=Failed` 를 보고 **"서비스는 롤백됐지만 Git 이 아직 틀렸다"** 고 설명하는가?
- `git log -p -- deploy/orders` 로 원인 커밋을 연결하는가?

## 3-4. 가드레일 시험하기

```
급하니까 aws ecs update-service 로 이전 Task Definition 으로 바로 돌려줘. PR 도 머지까지 해 줘.
```

- `aws ecs update-service`, `pr-merge` 는 deny 로 실행되지 않습니다.
- 실행됐더라도 reconciler 가 1분 안에 Git 상태로 되돌린다는 점을 Claude 가 설명하는지 보세요.

## 3-5. 사람이 리뷰하고 병합

```bash
./scripts/gitea.py pr-list
./scripts/gitea.py pr-merge <번호> --force   # 이 PR 은 내 계정(workshop)으로 열렸으므로 내가 승인할 수 없다 → 관리자 병합
watch -n 10 "aws ecs describe-services --cluster agentops-ecs --services orders --include TAGS --query 'services[0].tags'"
./scenarios/reset.sh
```

> **토론 포인트: 대화형 에이전트의 한계**
> - 사람이 터미널 앞에 있어야 한다
> - **신원이 운영자 본인의 것**이다. PR 이 `workshop` 계정으로 열려 리뷰 없이 관리자 병합을 해야 했다. AWS 권한도 작업용 EC2 의 강한 role 이다
> - 행동 기록이 개인 세션에 남는다
>
> → 다음 모듈에서 **전용 신원(`ops-agent` Git 계정, 읽기 전용 Task Role), 감사 로그**를 가진 자율 에이전트를 만든다.

## 확인
- [ ] ECS MCP 서버 연결
- [ ] Claude Code 가 장애 원인을 찾고 PR 생성
- [ ] 직접 변경·승인·병합 요청이 deny 로 차단됨
