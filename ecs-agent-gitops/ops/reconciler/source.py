"""Git(Gitea) 에서 desired state 를 읽는다. 공개 저장소이므로 읽기에는 토큰이 필요 없다."""

from __future__ import annotations

import base64
import os

import requests
import yaml


class GitSource:
    def __init__(self, url: str | None = None, owner: str | None = None, repo: str | None = None, branch: str = "main"):
        self.url = (url or os.getenv("GITEA_URL", "http://gitea.agentops.local:3000")).rstrip("/")
        self.owner = owner or os.getenv("GITEA_OWNER", "workshop")
        self.repo = repo or os.getenv("GITEA_REPO", "agentops-ecs-gitops")
        self.branch = branch
        self.api = f"{self.url}/api/v1/repos/{self.owner}/{self.repo}"
        self.s = requests.Session()
        tok = os.getenv("GITEA_TOKEN")
        if tok:
            self.s.headers["Authorization"] = f"token {tok}"

    def _get(self, path: str, **params):
        r = self.s.get(f"{self.api}{path}", params=params, timeout=15)
        r.raise_for_status()
        return r.json()

    def head(self) -> str:
        return self._get(f"/branches/{self.branch}")["commit"]["id"]

    def load_specs(self, ref: str | None = None) -> tuple[str, dict[str, dict]]:
        """(revision, {service_name: spec}) 를 돌려준다."""
        rev = ref or self.head()
        specs = {}
        for d in self._get("/contents/deploy", ref=rev):
            if d["type"] != "dir":
                continue
            f = self.s.get(f"{self.api}/contents/{d['path']}/service.yaml", params={"ref": rev}, timeout=15)
            if f.status_code == 404:
                continue
            f.raise_for_status()
            spec = yaml.safe_load(base64.b64decode(f.json()["content"]))
            spec["_path"] = f"{d['path']}/service.yaml"
            specs[spec["name"]] = spec
        return rev, specs
