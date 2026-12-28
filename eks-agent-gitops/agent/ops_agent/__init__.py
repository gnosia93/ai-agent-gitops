"""EKS GitOps 운영 에이전트.

원칙: 클러스터는 읽기만 한다. 모든 변경은 Git Pull Request 로 제안하고, 사람이 승인하면 Argo CD 가 반영한다.
"""
