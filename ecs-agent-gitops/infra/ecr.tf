resource "aws_ecr_repository" "this" {
  for_each = toset(["orders", "ops"])

  name                 = "${var.name}/${each.key}"
  image_tag_mutability = "IMMUTABLE" # Git 에 적힌 태그 = 실제 이미지
  force_delete         = true

  image_scanning_configuration {
    scan_on_push = true
  }
}
