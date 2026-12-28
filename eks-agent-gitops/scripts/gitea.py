#!/usr/bin/env python3
"""워크샵용 Gitea 헬퍼 (표준 라이브러리만 사용).

환경 변수
  GITEA_URL       기본 http://localhost:3000  (kubectl -n gitea port-forward svc/gitea-http 3000:3000)
  GITEA_USER      관리자(사람) 계정. 기본 workshop
  GITEA_PASSWORD  관리자 비밀번호 (terraform -chdir=infra output -raw gitea_admin_password)
  GITEA_REPO      기본 agentops-eks-gitops

명령
  bootstrap                 저장소 생성, ops-agent 사용자 생성 + write 권한 + 토큰 발급, 라벨 생성 (토큰은 stdout 으로만)
  protect                   main 브랜치 보호 (직접 push 금지, 승인 1개 필요)
  pr-create HEAD TITLE [BODY]
  pr-list
  pr-approve N              관리자(사람)로 PR 승인
  pr-merge N [--force]      squash 병합 (--force: 관리자 권한으로 승인 없이 병합, GameDay 장애 주입용)
  cleanup-agent             열린 ops-agent PR/이슈를 닫고 브랜치 삭제
"""

import base64
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

URL = os.getenv("GITEA_URL", "http://localhost:3000").rstrip("/")
USER = os.getenv("GITEA_USER", "workshop")
PASSWORD = os.getenv("GITEA_PASSWORD", "")
REPO = os.getenv("GITEA_REPO", "agentops-eks-gitops")
AGENT = "ops-agent"


def call(method, path, body=None, user=USER, password=PASSWORD, ok=(200, 201, 204)):
    req = urllib.request.Request(f"{URL}/api/v1{path}", method=method)
    req.add_header("Authorization", "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode())
    req.add_header("Content-Type", "application/json")
    data = json.dumps(body).encode() if body is not None else None
    try:
        with urllib.request.urlopen(req, data, timeout=20) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        if e.code in ok:
            return e.code, None
        msg = e.read().decode()[:400]
        return e.code, {"error": msg}


def must(status_body, *ok):
    status, body = status_body
    if status not in (ok or (200, 201, 204)):
        sys.exit(f"Gitea API 실패 {status}: {body}")
    return body


R = f"/repos/{USER}/{REPO}"


def bootstrap():
    s, _ = call("GET", R)
    if s == 404:
        must(call("POST", "/user/repos", {"name": REPO, "private": False, "default_branch": "main", "auto_init": False}))
        print(f"repo created: {URL}/{USER}/{REPO}", file=sys.stderr)

    agent_pw = secrets.token_urlsafe(18)
    s, _ = call("GET", f"/users/{AGENT}")
    if s == 404:
        must(call("POST", "/admin/users", {
            "username": AGENT, "email": f"{AGENT}@agentops.local", "password": agent_pw,
            "must_change_password": False, "full_name": "Ops Agent (bot)",
        }))
    else:  # 재실행 시 비밀번호를 새로 설정해 토큰을 다시 발급할 수 있게 한다
        must(call("PATCH", f"/admin/users/{AGENT}", {"login_name": AGENT, "source_id": 0, "password": agent_pw, "must_change_password": False}))
    must(call("PUT", f"{R}/collaborators/{AGENT}", {"permission": "write"}))

    labels = must(call("GET", f"{R}/labels?limit=50")) or []
    if not any(lb["name"] == "ops-agent" for lb in labels):
        must(call("POST", f"{R}/labels", {"name": "ops-agent", "color": "#e11d48", "description": "opened by ops-agent"}))

    tok = must(call("POST", f"/users/{AGENT}/tokens",
                    {"name": f"agent-{secrets.token_hex(3)}", "scopes": ["write:repository", "write:issue", "read:user"]},
                    user=AGENT, password=agent_pw))
    print(tok["sha1"])  # stdout 에는 토큰만 출력: AGENT_TOKEN=$(./scripts/gitea.py bootstrap)


def protect():
    body = {
        "rule_name": "main", "branch_name": "main",
        "enable_push": False,               # 누구도 main 에 직접 push 불가 → 변경은 PR 로만
        "required_approvals": 1,            # 사람 1명 승인 필요
        "enable_approvals_whitelist": False,
        "dismiss_stale_approvals": True,
        "block_on_rejected_reviews": True,
        "block_on_outdated_branch": False,
        "block_admin_merge_override": False,  # 관리자 강제 병합 허용 (GameDay 장애 주입용)
    }
    s, b = call("POST", f"{R}/branch_protections", body)
    if s == 403 or (b and "already exist" in str(b)):
        must(call("PATCH", f"{R}/branch_protections/main", body))
    elif s not in (200, 201):
        sys.exit(f"branch protection 실패 {s}: {b}")
    print("main branch protected (no direct push, 1 approval)")


def pr_create(head, title, body=""):
    # push 직후에는 Gitea 가 새 브랜치를 아직 인덱싱하지 않아 404 가 날 수 있다 → 잠시 재시도
    for _ in range(15):
        s, pr = call("POST", f"{R}/pulls", {"head": head, "base": "main", "title": title, "body": body})
        if s != 404:
            break
        time.sleep(1)
    if s not in (200, 201):
        sys.exit(f"PR 생성 실패 {s}: {pr}")
    print(pr["number"])


def pr_list():
    for p in must(call("GET", f"{R}/pulls?state=open&limit=50")) or []:
        print(f"#{p['number']:<4} {p['user']['login']:<10} {p['head']['ref']:<28} {p['title']}")


def pr_approve(n):
    must(call("POST", f"{R}/pulls/{n}/reviews", {"event": "APPROVED", "body": "LGTM (human reviewer)"}))
    print(f"#{n} approved")


def pr_merge(n, force=False):
    must(call("POST", f"{R}/pulls/{n}/merge",
              {"Do": "squash", "delete_branch_after_merge": True, "force_merge": force}))
    print(f"#{n} merged")


def cleanup_agent():
    for p in must(call("GET", f"{R}/pulls?state=open&limit=50")) or []:
        if p["head"]["ref"].startswith(("ops-agent/", "ops/", "chaos/")):
            must(call("PATCH", f"{R}/pulls/{p['number']}", {"state": "closed"}))
            call("DELETE", f"{R}/branches/{urllib.parse.quote(p['head']['ref'], safe='')}")
            print(f"closed PR #{p['number']}")
    for i in must(call("GET", f"{R}/issues?state=open&type=issues&labels=ops-agent&limit=50")) or []:
        must(call("PATCH", f"{R}/issues/{i['number']}", {"state": "closed"}))
        print(f"closed issue #{i['number']}")


if __name__ == "__main__":
    if not PASSWORD:
        sys.exit("GITEA_PASSWORD 가 필요합니다 (terraform -chdir=infra output -raw gitea_admin_password)")
    cmd, *args = sys.argv[1:] or ["-h"]
    {
        "bootstrap": bootstrap, "protect": protect, "pr-create": pr_create, "pr-list": pr_list,
        "pr-approve": pr_approve,
        "pr-merge": lambda n, *f: pr_merge(n, "--force" in f), "cleanup-agent": cleanup_agent,
    }.get(cmd, lambda *a: sys.exit(__doc__))(*args)
