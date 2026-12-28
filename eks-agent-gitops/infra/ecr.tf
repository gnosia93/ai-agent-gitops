resource "aws_ecr_repository" "this" {
  for_each = toset(["sample-app", "ops-agent"])

  name                 = "${var.name}/${each.key}"
  image_tag_mutability = "IMMUTABLE" # 태그 재사용 금지: Git 의 태그 = 실제 이미지
  force_delete         = true

  image_scanning_configuration {
    scan_on_push = true
  }
}
