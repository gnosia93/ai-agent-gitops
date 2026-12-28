"""AWS 조회 도구 (read-only). IAM Role 에 허용된 Describe 계열 API 만 호출한다."""

from __future__ import annotations

import json

import boto3
from anthropic import beta_tool
from anthropic.lib.tools import ToolError
from botocore.exceptions import ClientError

from .config import Config


def build_tools(cfg: Config) -> list:
    ecr = boto3.client("ecr", region_name=cfg.aws_region)

    @beta_tool
    def list_image_tags(image: str, limit: int = 10) -> str:
        """ECR 저장소에 실제로 존재하는 이미지 태그를 최근 push 순으로 본다. 이미지 태그를 바꾸는 수정을 제안하기 전에 반드시 확인한다.

        Args:
            image: 이미지 전체 이름 또는 저장소 이름. 예: 123456789012.dkr.ecr.ap-northeast-2.amazonaws.com/agentops-eks/sample-app 또는 agentops-eks/sample-app
            limit: 가져올 개수 (최대 50).
        """
        repo = image.split(".amazonaws.com/")[-1].split(":")[0]
        try:
            pages = ecr.get_paginator("describe_images").paginate(repositoryName=repo, filter={"tagStatus": "TAGGED"})
            imgs = [d for p in pages for d in p["imageDetails"]]
        except ClientError as e:
            raise ToolError(f"ECR 조회 실패: {e.response['Error']['Code']}: {e.response['Error']['Message']}")
        imgs.sort(key=lambda d: d["imagePushedAt"], reverse=True)
        rows = [
            {"tags": d.get("imageTags", []), "pushedAt": d["imagePushedAt"].isoformat(), "digest": d["imageDigest"][:19]}
            for d in imgs[: min(limit, 50)]
        ]
        return json.dumps({"repository": repo, "images": rows}, ensure_ascii=False, indent=1)

    return [list_image_tags]
