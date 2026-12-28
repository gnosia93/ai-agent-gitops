"""에이전트가 제안하는 Git 변경에 대한 코드 레벨 가드레일.

프롬프트로 "하지 마라"고 하는 것과 별개로, 여기서 막힌 변경은 PR 로 만들어지지 않는다.
사람 리뷰(CODEOWNERS + branch protection) 이전의 1차 방어선이다.
"""

from __future__ import annotations

import posixpath

import yaml

MAX_FILES_PER_PR = 3
MAX_FILE_BYTES = 50_000
MAX_REPLICAS = 10

FORBIDDEN_KINDS = {
    "Secret",
    "ClusterRole",
    "ClusterRoleBinding",
    "Role",
    "RoleBinding",
    "ServiceAccount",
    "Namespace",
    "CustomResourceDefinition",
    "MutatingWebhookConfiguration",
    "ValidatingWebhookConfiguration",
}

# 이 키가 true 로 설정되면 거부
FORBIDDEN_TRUE_KEYS = {"privileged", "hostNetwork", "hostPID", "hostIPC", "allowPrivilegeEscalation"}

# 원본에 있던 보안 설정이 새 버전에서 사라지면 거부 (보안 약화 방지)
MUST_KEEP_SNIPPETS = ("readOnlyRootFilesystem: true", "runAsNonRoot: true", "drop:")


def _walk(node, path=()):
    if isinstance(node, dict):
        for k, v in node.items():
            yield path + (k,), k, v
            yield from _walk(v, path + (k,))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _walk(v, path + (i,))


def check_file(path: str, old: str | None, new: str, allowed_paths: tuple[str, ...]) -> list[str]:
    """단일 파일 변경을 검사해 위반 사항 목록을 돌려준다. 빈 리스트면 통과."""
    v: list[str] = []
    norm = posixpath.normpath(path)
    if norm != path or path.startswith("/") or ".." in path.split("/"):
        v.append(f"{path}: 정규화되지 않은 경로")
    if not any(norm.startswith(p) for p in allowed_paths):
        v.append(f"{path}: 허용 경로({', '.join(allowed_paths)}) 밖의 파일")
    if len(new.encode()) > MAX_FILE_BYTES:
        v.append(f"{path}: 파일 크기 제한({MAX_FILE_BYTES} bytes) 초과")

    if path.endswith((".yaml", ".yml")):
        try:
            docs = [d for d in yaml.safe_load_all(new) if d is not None]
        except yaml.YAMLError as e:
            return v + [f"{path}: YAML 파싱 실패: {e}"]
        for doc in docs:
            if not isinstance(doc, dict):
                continue
            kind = doc.get("kind")
            if kind in FORBIDDEN_KINDS:
                v.append(f"{path}: {kind} 리소스는 에이전트가 변경할 수 없음")
            for p, key, val in _walk(doc):
                if key in FORBIDDEN_TRUE_KEYS and val is True:
                    v.append(f"{path}: {'.'.join(map(str, p))}=true 는 금지")
                if key == "hostPath":
                    v.append(f"{path}: hostPath 볼륨 금지")
                if key == "add" and len(p) >= 2 and p[-2] == "capabilities" and val:
                    v.append(f"{path}: capabilities.add 금지")
                if key == "replicas" and isinstance(val, int) and not (1 <= val <= MAX_REPLICAS):
                    v.append(f"{path}: replicas={val} 는 허용 범위(1~{MAX_REPLICAS}) 밖")

    if old:
        for snippet in MUST_KEEP_SNIPPETS:
            if snippet in old and snippet not in new:
                v.append(f"{path}: 기존 보안 설정 '{snippet}' 이 제거됨")
    return v


def check_changeset(changes: dict[str, tuple[str | None, str]], allowed_paths: tuple[str, ...]) -> list[str]:
    """changes: {path: (old_content_or_None, new_content)}"""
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
