# 정리 (10m)

```bash
cd ~/agentops-eks-gitops

# 1. Argo CD 가 만든 리소스 삭제 (App of Apps 삭제 → 하위 앱 → 워크로드, 에이전트 포함)
#    kubectl scale 로 에이전트를 끄면 selfHeal 이 바로 되돌리므로 root 앱부터 지운다
kubectl -n argocd patch application root --type merge -p '{"metadata":{"finalizers":["resources-finalizer.argocd.argoproj.io"]}}'
kubectl -n argocd delete application root --wait=true

# 2. 포트 포워딩 종료
pkill -f "kubectl.*port-forward" || true

# 3. 인프라 삭제 (EKS, Gitea 볼륨, Argo CD, ECR, IAM, VPC)
terraform -chdir=infra destroy
```

- Gitea 데이터(EBS 볼륨)는 StorageClass 의 `reclaimPolicy: Delete` 로 함께 삭제됩니다 (`gitea.tf` 에서 차트 기본값 `helm.sh/resource-policy: keep` 을 꺼 두었기 때문).
- ECR 저장소는 `force_delete = true` 라 이미지가 남아 있어도 삭제됩니다.
- 작업용 EC2 와 그 instance role 은 이 워크샵이 만든 것이 아니므로 그대로 둡니다.

확인:

```bash
aws eks list-clusters --region ap-northeast-2
aws ecr describe-repositories --region ap-northeast-2 --query "repositories[?starts_with(repositoryName,'agentops-eks')]"
# 남은 EBS 볼륨이 없어야 한다
aws ec2 describe-volumes --region ap-northeast-2 --filters Name=tag:eks:eks-cluster-name,Values=agentops-eks --query "Volumes[].[VolumeId,State]"
```
