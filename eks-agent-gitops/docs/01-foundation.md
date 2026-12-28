# Module 1. Foundation: EKS + Argo CD + Gitea (30m)

## 목표
- Terraform 으로 **플랫폼 계층**(VPC, EKS Auto Mode, Argo CD, Gitea, ECR, 에이전트 IAM)을 만든다.
- 이후 **애플리케이션 계층**은 전부 Git(Argo CD)으로 관리한다. Terraform 과 GitOps 의 경계를 이해한다.
- 사람(`workshop`)과 에이전트(`ops-agent`)를 **서로 다른 Git 신원**으로 만든다.

## 1-1. 배포

```bash
cd ~/agentops-eks-gitops/infra
terraform init
terraform apply            # 약 15~20분. 기다리는 동안 아래 1-2 를 읽는다
```

## 1-2. 무엇이 만들어지나

| 파일 | 리소스 | 포인트 |
| --- | --- | --- |
| `vpc.tf` | VPC, private/public subnet, NAT 1개 | 비용 절감용 단일 NAT |
| `eks.tf` | EKS Auto Mode | 노드·스토리지·LB·Pod Identity Agent 를 AWS 가 관리. 노드 관리 대신 운영 에이전트에 집중 |
| `argocd.tf` | Argo CD (Helm) | Git 폴링 주기 60s 로 단축 |
| `gitea.tf` | Gitea (Helm) + EBS StorageClass | 클러스터 안의 Git 서버. Argo CD 와 에이전트는 `gitea-http.gitea.svc` 로 접근 |
| `ecr.tf` | `sample-app`, `ops-agent` 저장소 | **IMMUTABLE 태그**: Git 에 적힌 태그와 실제 이미지가 1:1 |
| `iam-agent.tf` | 에이전트 IAM Role + Pod Identity association | Bedrock 호출, ECR 태그 조회, EKS describe 뿐 |

> **토론 포인트: 에이전트의 권한은 어디서 제한하나?**
> - AWS 권한: IAM Role (Bedrock 호출과 조회만)
> - 클러스터 권한: Kubernetes RBAC (read-only ClusterRole, Module 05)
> - 변경 권한: Gitea 의 별도 계정(write, 관리자 아님) + main 브랜치 보호(직접 push 금지, 사람 승인 1개)
> - 변경 내용: 코드 가드레일 `policy.py` (Module 04)
>
> 프롬프트의 "하지 마"는 이 중 어디에도 들어가지 않습니다. 프롬프트는 **방향**이고, 권한은 **경계**입니다.

## 1-3. 클러스터 접속

```bash
cd ~/agentops-eks-gitops
$(terraform -chdir=infra output -raw kubeconfig_command)
kubectl get nodes
kubectl -n argocd get pods
kubectl -n gitea get pods,pvc
```

UI 와 API 접근용 포트 포워딩을 별도 터미널에서 띄워 둡니다 (워크샵 내내 유지):

```bash
kubectl -n gitea  port-forward svc/gitea-http    3000:3000 &
kubectl -n argocd port-forward svc/argocd-server 8080:80   &
```

브라우저로 보고 싶다면 내 PC 에서 SSM 포트 포워딩으로 작업용 EC2 의 3000/8080 에 붙습니다:

```bash
aws ssm start-session --target <instance-id> \
  --document-name AWS-StartPortForwardingSession --parameters '{"portNumber":["3000"],"localPortNumber":["3000"]}'
```

비밀번호:

```bash
export GITEA_PASSWORD=$(terraform -chdir=infra output -raw gitea_admin_password)   # Gitea: workshop / 이 값
kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 -d; echo  # Argo CD: admin
```

## 1-4. Gitea 저장소와 에이전트 계정 만들기

```bash
export AGENT_TOKEN=$(./scripts/gitea.py bootstrap)
echo ${AGENT_TOKEN:0:6}...      # 에이전트용 토큰. 파일에 저장하지 않는다
```

`bootstrap` 이 하는 일:

| 단계 | 내용 |
| --- | --- |
| 저장소 | `workshop/agentops-eks-gitops` (public: Argo CD 가 인증 없이 pull) |
| 에이전트 계정 | `ops-agent` 사용자 생성, 저장소에 **write** 권한 (관리자 아님) |
| 토큰 | `ops-agent` 의 API 토큰 (`write:repository`, `write:issue`) |
| 라벨 | `ops-agent` (에이전트가 연 PR/이슈 표시) |

## 1-5. 첫 push 와 브랜치 보호

ECR 주소를 매니페스트에 채우고 push 합니다:

```bash
./scripts/configure-repo.sh
git init -b main && git add . && git commit -m "initial import"
git remote add origin "http://workshop:${GITEA_PASSWORD}@localhost:3000/workshop/agentops-eks-gitops.git"
git push -u origin main
./scripts/gitea.py protect
```

> 워크샵 편의상 원격 URL 에 비밀번호를 넣었습니다. 작업용 EC2 밖으로 나가지 않는 값이지만, 운영에서는 credential helper 나 SSH 키를 씁니다.

`protect` 가 거는 규칙:

| 규칙 | 의미 |
| --- | --- |
| `enable_push: false` | **누구도** main 에 직접 push 불가. 변경은 PR 로만 |
| `required_approvals: 1` | 승인 1개가 있어야 병합. 에이전트 PR 은 사람(`workshop`)이 승인 |
| `block_admin_merge_override: false` | 관리자는 승인 없이 강제 병합 가능 (GameDay 에서 "리뷰 없이 들어간 실수"를 재현할 때만 씀) |

확인:

```bash
git commit --allow-empty -m "test direct push" && git push   # → rejected 이어야 정상
git reset --hard HEAD~1
```

## 확인
- [ ] `kubectl -n argocd get pods`, `kubectl -n gitea get pods` 전부 Running
- [ ] Gitea UI(http://localhost:3000)에 `workshop/agentops-eks-gitops` 저장소와 `ops-agent` 사용자가 보임
- [ ] main 직접 push 가 거부됨
- [ ] `grep -rn __ECR_REGISTRY__ gitops` 결과 없음
