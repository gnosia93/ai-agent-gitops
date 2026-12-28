# 운영 에이전트용 IAM Role (EKS Pod Identity).
# 에이전트가 AWS 에서 할 수 있는 일은 "Bedrock 호출", "ECR 이미지 태그 조회", "클러스터 메타데이터 조회" 뿐이다.
# Kubernetes 안에서의 권한은 gitops/platform/ops-agent/rbac.yaml 의 read-only ClusterRole 로 제한한다.

data "aws_iam_policy_document" "agent_trust" {
  statement {
    actions = ["sts:AssumeRole", "sts:TagSession"]
    principals {
      type        = "Service"
      identifiers = ["pods.eks.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "agent" {
  name               = "${var.name}-ops-agent"
  assume_role_policy = data.aws_iam_policy_document.agent_trust.json
}

data "aws_iam_policy_document" "agent" {
  statement {
    sid = "InvokeClaudeOnBedrock"
    actions = [
      "bedrock:InvokeModel",
      "bedrock:InvokeModelWithResponseStream",
    ]
    # global cross-region inference profile 은 여러 리전의 foundation model 로 라우팅된다.
    resources = [
      "arn:aws:bedrock:*:*:inference-profile/*",
      "arn:aws:bedrock:*::foundation-model/anthropic.*",
    ]
  }

  statement {
    sid       = "ReadImageTags"
    actions   = ["ecr:DescribeImages", "ecr:ListImages"]
    resources = [for r in aws_ecr_repository.this : r.arn]
  }

  statement {
    sid       = "ReadClusterMetadata"
    actions   = ["eks:DescribeCluster", "eks:ListNodegroups", "eks:DescribeNodegroup"]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "agent" {
  role   = aws_iam_role.agent.id
  policy = data.aws_iam_policy_document.agent.json
}

resource "aws_eks_pod_identity_association" "agent" {
  cluster_name    = module.eks.cluster_name
  namespace       = var.agent_namespace
  service_account = var.agent_service_account
  role_arn        = aws_iam_role.agent.arn
}
