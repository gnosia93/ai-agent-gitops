"""에이전트가 제안하는 deploy/<service>/service.yaml 변경에 대한 코드 레벨 가드레일.

프롬프트로 "하지 마라"고 하는 것과 별개로, 여기서 막힌 변경은 PR 로 만들어지지 않는다.
"""

from __future__ import annotations

import posixpath
import re

import yaml

MAX_FILES_PER_PR = 2
MAX_FILE_BYTES = 20_000
MAX_DESIRED = 10

# Fargate 에서 유효한 cpu → memory 조합 (MiB)
FARGATE = {
    256: {512, 1024, 2048},
    512: set(range(1024, 4097, 1024)),
    1024: set(range(2048, 8193, 1024)),
    2048: set(range(4096, 16385, 1024)),
    4096: set(range(8192, 30721, 1024)),
}

IMAGE_RE = re.compile(r"^\d{12}\.dkr\.ecr\.[a-z0-9-]+\.amazonaws\.com/agentops-ecs/[a-z0-9._/-]+:[A-Za-z0-9._-]+$")

# 에이전트가 바꿀 수 없는 필드: 권한·네트워크·비밀 연결은 플랫폼 팀 소관
FROZEN = ("name", "taskRole", "loadBalancer", ("container", "secrets"), ("container", "command"), ("container", "writablePaths"))


def _get(d: dict, key):
    if isinstance(key, tuple):
        for k in key:
            d = (d or {}).get(k)
        return d
    return (d or {}).get(key)


def check_file(path: str, old: str | None, new: str, allowed_paths: tuple[str, ...]) -> list[str]:
    v: list[str] = []
    norm = posixpath.normpath(path)
    if norm != path or path.startswith("/") or ".." in path.split("/"):
        v.append(f"{path}: 정규화되지 않은 경로")
    if not any(norm.startswith(p) for p in allowed_paths):
        v.append(f"{path}: 허용 경로({', '.join(allowed_paths)}) 밖의 파일")
    if not path.endswith("service.yaml"):
        v.append(f"{path}: service.yaml 만 수정할 수 있음")
    if len(new.encode()) > MAX_FILE_BYTES:
        v.append(f"{path}: 파일 크기 제한 초과")
    try:
        spec = yaml.safe_load(new)
    except yaml.YAMLError as e:
        return v + [f"{path}: YAML 파싱 실패: {e}"]
    if not isinstance(spec, dict):
        return v + [f"{path}: service.yaml 최상위가 mapping 이 아님"]

    c = spec.get("container") or {}
    img = str(c.get("image", ""))
    if not IMAGE_RE.match(img):
        v.append(f"{path}: image '{img}' 는 이 계정 ECR(agentops-ecs/*) 의 태그 지정 이미지가 아님")
    if "privileged" in str(new):
        v.append(f"{path}: privileged 설정 금지")
    dc = spec.get("desiredCount")
    if not isinstance(dc, int) or not (1 <= dc <= MAX_DESIRED):
        v.append(f"{path}: desiredCount={dc} 는 허용 범위(1~{MAX_DESIRED}) 밖")
    cpu, mem = spec.get("cpu"), spec.get("memory")
    if cpu not in FARGATE or mem not in FARGATE.get(cpu, set()):
        v.append(f"{path}: Fargate 에서 유효하지 않은 cpu/memory 조합 ({cpu}/{mem})")

    if old:
        try:
            prev = yaml.safe_load(old) or {}
        except yaml.YAMLError:
            prev = {}
        for key in FROZEN:
            if _get(prev, key) != _get(spec, key):
                label = ".".join(key) if isinstance(key, tuple) else key
                v.append(f"{path}: '{label}' 은(는) 에이전트가 바꿀 수 없음 (플랫폼 팀 소관)")
        if _get(prev, ("container", "readonlyRootFilesystem")) is True and c.get("readonlyRootFilesystem") is not True:
            v.append(f"{path}: 기존 보안 설정 readonlyRootFilesystem: true 가 제거됨")
    return v


def check_changeset(changes: dict[str, tuple[str | None, str]], allowed_paths: tuple[str, ...]) -> list[str]:
    v: list[str] = []
    if not changes:
        v.append("변경된 파일이 없음")
    if len(changes) > MAX_FILES_PER_PR:
        v.append(f"한 PR 에 {MAX_FILES_PER_PR}개 초과 파일 변경 금지 (현재 {len(changes)}개)")
    for path, (old, new) in changes.items():
        if old == new:
            v.append(f"{path}: 내용이 바뀌지 않음")
        v.extend(check_file(path, old, new, allowed_paths))
    return v
