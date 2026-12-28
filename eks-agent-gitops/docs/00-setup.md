# Module 0. 사전 준비 (20m)

모든 실습은 **AWS 안의 작업용 EC2 인스턴스**에서 진행합니다. AWS 호출과 Bedrock(Claude) 호출은 그 인스턴스의 **instance role** 로 인증하므로 액세스 키가 필요 없습니다. Git 서버도 외부 서비스가 아니라 **클러스터 안의 Gitea** 를 씁니다(Module 01 에서 함께 생성). 워크샵 전체가 AWS 계정 안에서 끝납니다.

## 0-1. 작업 환경

| 항목 | 권장 |
| --- | --- |
| 리전 | `ap-northeast-2` (서울) |
| 인스턴스 | Amazon Linux 2023, `t3.large` 이상, 디스크 30GB |
| IAM | 작업용 인스턴스의 instance role 을 사용 (VPC·EKS·IAM·ECR 생성 권한 필요) |
| 접속 | SSM Session Manager 또는 SSH. 브라우저로 Argo CD / Gitea UI 를 볼 때는 SSM 포트 포워딩 |

```bash
aws sts get-caller-identity          # instance role 이 보이면 OK
export AWS_REGION=ap-northeast-2
```

### 도구 설치 (Amazon Linux 2023)

```bash
sudo dnf install -y git docker jq python3.12 python3.12-pip
sudo systemctl enable --now docker && sudo usermod -aG docker $USER && newgrp docker

# terraform
sudo dnf install -y dnf-plugins-core
sudo dnf config-manager --add-repo https://rpm.releases.hashicorp.com/AmazonLinux/hashicorp.repo
sudo dnf install -y terraform

# kubectl, helm
curl -sLO "https://dl.k8s.io/release/$(curl -sL https://dl.k8s.io/release/stable.txt)/bin/linux/amd64/kubectl"
sudo install kubectl /usr/local/bin/ && rm kubectl
curl -fsSL https://raw.githubusercontent.com/helm/helm/main/scripts/get-helm-3 | bash

# uv (EKS MCP 서버 실행용), Claude Code
curl -LsSf https://astral.sh/uv/install.sh | sh
curl -fsSL https://claude.ai/install.sh | bash
```

## 0-2. Bedrock 에서 Claude 사용 준비

1. Bedrock 콘솔 → **Model catalog** 에서 Anthropic **Claude Opus 5.5** 가 사용 가능한지 확인합니다. 계정에서 Anthropic 모델을 처음 쓰는 경우 use case 양식 제출이 필요할 수 있습니다.
2. 서울 리전에서는 **global cross-region inference profile** 을 씁니다.

```bash
aws bedrock list-inference-profiles --region ap-northeast-2 \
  --query "inferenceProfileSummaries[?contains(inferenceProfileId,'claude-opus')].[inferenceProfileId,status]" --output table
```

`global.anthropic.claude-opus-5-5` (에이전트 기본 모델)과 `global.anthropic.claude-opus-4-8` (안전 분류기가 요청을 거절했을 때 재시도할 fallback 모델)이 `ACTIVE` 인지 확인합니다.

> **Claude Opus 5.6 을 쓰려면:** Opus 5.6 은 30일 데이터 보존이 필요한 모델입니다. 계정의 Bedrock 데이터 보존 설정이 이를 허용하지 않으면
> `400 data retention mode 'default' is not available for this model` 오류가 납니다. 허용되는 계정이라면 `AGENT_MODEL=global.anthropic.claude-opus-5-6` 으로 바꿉니다.

동작 확인:

```bash
python3.12 -m venv ~/venv && . ~/venv/bin/activate
pip install "anthropic[bedrock]>=2.25"
python - <<'PY'
import anthropic
c = anthropic.AnthropicBedrock(aws_region="ap-northeast-2")
r = c.messages.create(model="global.anthropic.claude-opus-5-5", max_tokens=1024,
                      messages=[{"role": "user", "content": "한 문장으로 GitOps 를 설명해 줘"}])
print(r.content[-1].text)
PY
```

Claude Code 도 Bedrock 으로 연결합니다 (Module 03):

```bash
cat >> ~/.bashrc <<'EOF2'
export CLAUDE_CODE_USE_BEDROCK=1
export AWS_REGION=ap-northeast-2
export ANTHROPIC_MODEL=global.anthropic.claude-opus-5-5
EOF2
source ~/.bashrc
claude --version
```

## 0-3. 워크샵 소스 준비

```bash
git clone <이 워크샵 소스> ~/workshop
cp -r ~/workshop/container-agent-ops/eks-agent-gitops ~/agentops-eks-gitops
cd ~/agentops-eks-gitops
```

이 디렉터리 전체가 Module 01 에서 Gitea 에 올릴 **GitOps 저장소**가 됩니다.

## 확인

- [ ] `aws sts get-caller-identity` 성공
- [ ] Bedrock 으로 Claude 응답 수신
- [ ] `terraform`, `kubectl`, `helm`, `docker`, `uv`, `claude` 설치
