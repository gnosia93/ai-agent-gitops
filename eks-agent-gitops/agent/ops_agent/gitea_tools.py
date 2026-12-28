"""GitOps 저장소(Gitea) 도구.

에이전트는 이 도구로만 "변경"을 할 수 있다. 변경은 항상
  1) stage_file_change 로 파일 전체 내용을 스테이징하고
  2) open_pull_request 에서 policy 검사를 통과하면
  3) ops-agent/<fingerprint> 브랜치에 커밋 하나로 올리고 PR 을 연다.
base 브랜치(main)에 쓰는 코드 경로는 없고, Gitea branch protection 이 main 직접 push 를 막는다.
에이전트 계정(ops-agent)은 관리자가 아니므로 사람의 승인 없이는 병합할 수 없다.
"""

from __future__ import annotations

import base64
import difflib
import json
from dataclasses import dataclass, field

import requests
from anthropic import beta_tool
from anthropic.lib.tools import ToolError

from . import audit, policy
from .config import Config

AGENT_LABEL = "ops-agent"


class Gitea:
    def __init__(self, cfg: Config):
        if not cfg.git_token:
            raise RuntimeError("GITEA_TOKEN 이 필요합니다")
        self.cfg = cfg
        self.repo = f"{cfg.git_url}/api/v1/repos/{cfg.git_owner}/{cfg.git_repo}"
        self.s = requests.Session()
        self.s.headers.update({"Authorization": f"token {cfg.git_token}", "Accept": "application/json"})

    def req(self, method: str, path: str, ok=(200, 201, 204), **kw) -> requests.Response:
        r = self.s.request(method, f"{self.repo}{path}", timeout=20, **kw)
        if r.status_code not in ok:
            raise ToolError(f"Gitea {method} {path} -> {r.status_code}: {r.text[:500]}")
        return r

    def get_file(self, path: str, ref: str) -> tuple[str | None, str | None]:
        r = self.s.get(f"{self.repo}/contents/{path}", params={"ref": ref}, timeout=20)
        if r.status_code == 404:
            return None, None
        if r.status_code != 200:
            raise ToolError(f"Gitea get {path} -> {r.status_code}: {r.text[:300]}")
        j = r.json()
        if isinstance(j, list) or j.get("type") != "file":
            raise ToolError(f"{path} 는 파일이 아닙니다. list_repo_dir 를 쓰세요")
        return base64.b64decode(j["content"]).decode(), j["sha"]

    def branch_exists(self, branch: str) -> bool:
        r = self.s.get(f"{self.repo}/branches/{branch}", timeout=20)
        if r.status_code not in (200, 404):
            raise ToolError(f"Gitea branch {branch} -> {r.status_code}")
        return r.status_code == 200

    def label_id(self, name: str) -> int | None:
        for lb in self.req("GET", "/labels", params={"limit": 50}).json():
            if lb["name"] == name:
                return lb["id"]
        return None

    def open_agent_prs(self) -> list[dict]:
        prs = self.req("GET", "/pulls", params={"state": "open", "limit": 50}).json()
        return [p for p in prs if p["head"]["ref"].startswith("ops-agent/")]


@dataclass
class ChangeSet:
    """한 번의 조사 세션에서 스테이징한 파일 변경. {path: (old, new)}"""

    fingerprint: str
    files: dict[str, tuple[str | None, str]] = field(default_factory=dict)
    result_url: str | None = None

    def diff(self) -> str:
        out = []
        for path, (old, new) in self.files.items():
            out.extend(
                difflib.unified_diff(
                    (old or "").splitlines(keepends=True),
                    new.splitlines(keepends=True),
                    fromfile=f"a/{path}",
                    tofile=f"b/{path}",
                )
            )
        return "".join(out)


def build_tools(cfg: Config, git: Gitea, cs: ChangeSet) -> list:
    base = cfg.base_branch
    branch = f"ops-agent/{cs.fingerprint}"

    @beta_tool
    def read_repo_file(path: str) -> str:
        """GitOps 저장소의 파일 내용을 base 브랜치 기준으로 읽는다. 매니페스트를 수정하기 전에 반드시 현재 내용을 읽는다.

        Args:
            path: 저장소 루트 기준 경로. 예: gitops/workloads/sample-app/deployment.yaml
        """
        content, _ = git.get_file(path, base)
        if content is None:
            raise ToolError(f"{path} 없음")
        return audit.clip(content)

    @beta_tool
    def list_repo_dir(path: str) -> str:
        """GitOps 저장소 디렉터리의 파일 목록을 본다.

        Args:
            path: 저장소 루트 기준 디렉터리 경로. 예: gitops/workloads
        """
        items = git.req("GET", f"/contents/{path}", params={"ref": base}).json()
        if not isinstance(items, list):
            return f"{path} 는 파일입니다"
        return "\n".join(f"{i['type']:4} {i['path']}" for i in items)

    @beta_tool
    def list_recent_commits(path: str = "gitops/", limit: int = 10) -> str:
        """base 브랜치에서 특정 경로를 바꾼 최근 커밋을 본다. "장애 직전에 무엇이 바뀌었나"를 확인할 때 쓴다.

        Args:
            path: 대상 경로 (파일 또는 디렉터리).
            limit: 가져올 커밋 수 (최대 30).
        """
        commits = git.req(
            "GET",
            "/commits",
            params={"sha": base, "path": path, "limit": min(limit, 30), "stat": "false", "files": "false", "verification": "false"},
        ).json()
        rows = [
            {
                "sha": c["sha"][:12],
                "date": c["commit"]["author"]["date"],
                "author": c["commit"]["author"]["name"],
                "message": c["commit"]["message"].splitlines()[0],
            }
            for c in commits
        ]
        return json.dumps(rows, ensure_ascii=False, indent=1)

    @beta_tool
    def get_commit_diff(sha: str) -> str:
        """커밋 하나의 메시지와 diff 를 본다.

        Args:
            sha: 커밋 SHA (list_recent_commits 의 짧은 SHA 가능).
        """
        c = git.req("GET", f"/git/commits/{sha}", params={"stat": "false", "files": "false", "verification": "false"}).json()
        diff = git.req("GET", f"/git/commits/{c['sha']}.diff").text
        return audit.clip(f"commit {c['sha']}\n{c['commit']['message']}\n\n{diff}")

    @beta_tool
    def list_open_agent_prs() -> str:
        """에이전트가 이전에 열어 둔(아직 병합되지 않은) PR 목록. 같은 문제로 PR 을 중복으로 열지 않기 위해 확인한다."""
        prs = git.open_agent_prs()
        if not prs:
            return "열린 ops-agent PR 없음"
        return "\n".join(f"#{p['number']} {p['title']} ({p['head']['ref']}) {p['html_url']}" for p in prs)

    @beta_tool
    def stage_file_change(path: str, new_content: str, reason: str) -> str:
        """수정할 파일의 '전체' 새 내용을 스테이징한다. 아직 아무것도 커밋되지 않는다.
        최소한의 변경만 한다: 장애 원인과 무관한 줄은 원본 그대로 둔다. 같은 파일을 다시 스테이징하면 덮어쓴다.

        Args:
            path: 저장소 루트 기준 파일 경로.
            new_content: 파일의 전체 새 내용 (부분 patch 가 아님).
            reason: 이 파일을 바꾸는 이유 한 줄.
        """
        old, _ = git.get_file(path, base)
        violations = policy.check_file(path, old, new_content, cfg.allowed_paths)
        if violations:
            raise ToolError("policy 위반으로 스테이징 거부:\n- " + "\n- ".join(violations))
        cs.files[path] = (old, new_content)
        audit.log("stage", path=path, reason=reason)
        d = "".join(
            difflib.unified_diff((old or "").splitlines(keepends=True), new_content.splitlines(keepends=True), path, path)
        )
        return f"스테이징됨: {path}\n{d or '(변경 없음)'}"

    @beta_tool
    def open_pull_request(title: str, body: str) -> str:
        """스테이징한 변경으로 PR 을 연다. 병합은 사람이 리뷰·승인한 뒤에 한다. 세션당 한 번만 호출한다.

        Args:
            title: PR 제목. 예: "fix(sample-app): PAYMENT_API_URL 누락으로 인한 CrashLoopBackOff 복구"
            body: Markdown 본문. 증상 / 근거(관찰한 이벤트·로그·커밋) / 근본 원인 / 변경 내용 / 위험도 / 롤백 방법 / 병합 후 확인 방법 을 포함한다.
        """
        if cs.result_url:
            raise ToolError(f"이미 이 세션에서 생성함: {cs.result_url}")
        violations = policy.check_changeset(cs.files, cfg.allowed_paths)
        if violations:
            raise ToolError("policy 위반으로 PR 생성 거부:\n- " + "\n- ".join(violations))

        diff = cs.diff()
        full_body = (
            f"{body}\n\n---\n<details><summary>diff</summary>\n\n```diff\n{diff}\n```\n</details>\n\n"
            f"_opened by ops-agent · fingerprint `{cs.fingerprint}`_"
        )
        if cfg.dry_run:
            audit.log("dry_run_pr", title=title, diff=diff)
            cs.result_url = "dry-run"
            return f"[DRY RUN] PR 을 만들지 않았습니다.\n제목: {title}\n{diff}"

        if git.branch_exists(branch):
            raise ToolError(f"브랜치 {branch} 가 이미 있습니다. 같은 문제로 PR 이 열려 있을 수 있습니다")
        files = []
        for path, (old, new) in cs.files.items():
            _, sha = git.get_file(path, base)
            op = {"operation": "update" if sha else "create", "path": path, "content": base64.b64encode(new.encode()).decode()}
            if sha:
                op["sha"] = sha
            files.append(op)
        # 파일 여러 개를 커밋 하나로, 새 브랜치에 올린다 (main 은 건드리지 않음)
        git.req(
            "POST",
            "/contents",
            json={
                "branch": base,
                "new_branch": branch,
                "message": f"ops-agent: {title}\n\nfingerprint: {cs.fingerprint}",
                "files": files,
            },
        )
        payload = {"title": title, "head": branch, "base": base, "body": full_body}
        lid = git.label_id(AGENT_LABEL)
        if lid:
            payload["labels"] = [lid]
        pr = git.req("POST", "/pulls", json=payload).json()
        cs.result_url = pr["html_url"]
        audit.log("pr_opened", url=pr["html_url"], number=pr["number"], files=list(cs.files))
        return f"PR #{pr['number']} 생성됨: {pr['html_url']}"

    @beta_tool
    def open_incident_issue(title: str, body: str) -> str:
        """Git 변경으로 고칠 수 없는 문제(용량, AWS 쿼터, 외부 의존성 장애, 원인 불명 등)를 사람에게 넘긴다.
        PR 대신 이것을 쓴다. 세션당 한 번만 호출한다.

        Args:
            title: 이슈 제목.
            body: Markdown 본문. 증상 / 근거 / 추정 원인과 확신도 / 사람이 확인해야 할 것 / 권장 조치.
        """
        if cs.result_url:
            raise ToolError(f"이미 이 세션에서 생성함: {cs.result_url}")
        full_body = f"{body}\n\n_opened by ops-agent · fingerprint `{cs.fingerprint}`_"
        if cfg.dry_run:
            audit.log("dry_run_issue", title=title)
            cs.result_url = "dry-run"
            return f"[DRY RUN] 이슈를 만들지 않았습니다.\n제목: {title}"
        payload = {"title": title, "body": full_body}
        lid = git.label_id(AGENT_LABEL)
        if lid:
            payload["labels"] = [lid]
        issue = git.req("POST", "/issues", json=payload).json()
        cs.result_url = issue["html_url"]
        audit.log("issue_opened", url=issue["html_url"], number=issue["number"])
        return f"이슈 #{issue['number']} 생성됨: {issue['html_url']}"

    return [
        read_repo_file,
        list_repo_dir,
        list_recent_commits,
        get_commit_diff,
        list_open_agent_prs,
        stage_file_change,
        open_pull_request,
        open_incident_issue,
    ]
