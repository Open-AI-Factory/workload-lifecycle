from datetime import datetime, timezone, timedelta
from urllib.parse import quote, urlsplit
import requests
from app.core.config import config


class GitLabError(Exception):
    CODES = {"GITLAB_NOT_CONFIGURED", "GITLAB_REQUEST_FAILED", "GITLAB_CONNECTION_FAILED",
             "GITLAB_GROUP_NOT_FOUND", "GITLAB_GROUP_CREATE_FAILED", "GITLAB_GROUP_PATH_MISMATCH",
             "GITLAB_NAMESPACE_NOT_CONFIGURED", "GITLAB_NAMESPACE_MISMATCH", "GITLAB_PROJECT_NOT_FOUND",
             "GITLAB_PROJECT_CREATE_FAILED", "GITLAB_PROJECT_PATH_MISMATCH", "GITLAB_CLONE_URL_MISMATCH",
             "GITLAB_TOKEN_POLICY_NOT_CONFIGURED", "GITLAB_TOKEN_LIST_INVALID",
             "GITLAB_TOKEN_CREATE_FAILED", "GITLAB_TOKEN_REVOKE_FAILED", "GITLAB_PROJECT_LIST_INVALID",
             "GITLAB_BRANCH_PROTECT_FAILED"}

    def __init__(self, code):
        self.code = code if code in self.CODES else "GITLAB_REQUEST_FAILED"
        super().__init__(self.code)


def token_policy(access_level=None, ttl_days=None):
    level = config.GITLAB_NOTEBOOK_TOKEN_ACCESS_LEVEL if access_level is None else access_level
    days = config.GITLAB_NOTEBOOK_TOKEN_TTL_DAYS if ttl_days is None else ttl_days
    if level not in {30, 40} or not isinstance(days, int) or not 1 <= days <= 365:
        raise GitLabError("GITLAB_TOKEN_POLICY_NOT_CONFIGURED")
    return level, days


class GitLabClient:
    def __init__(self):
        self.base = config.GITLAB_URL.rstrip("/")
        parsed = urlsplit(self.base)
        if parsed.scheme != "https" or parsed.username or parsed.password or not config.GITLAB_API_TOKEN.get_secret_value():
            raise GitLabError("GITLAB_NOT_CONFIGURED")

    def request(self, method, path, body=None, missing=False):
        try:
            response = requests.request(method, self.base + "/api/v4" + path,
                headers={"PRIVATE-TOKEN": config.GITLAB_API_TOKEN.get_secret_value()},
                json=body, timeout=20, verify=False,
                allow_redirects=False)
            if missing and (response.status_code == 404 or 300 <= response.status_code < 400):
                return None
            if not 200 <= response.status_code < 300:
                raise GitLabError("GITLAB_REQUEST_FAILED")
            return response.json()
        except (requests.RequestException, ValueError):
            raise GitLabError("GITLAB_CONNECTION_FAILED") from None

    def ensure_group(self, path, create_if_missing=False):
        # Only the explicitly approved top-level default Group may be created.
        group = self.request("GET", "/groups/" + quote(path, safe=""), missing=True)
        if group is None:
            if not create_if_missing or path != "default":
                raise GitLabError("GITLAB_GROUP_NOT_FOUND")
            try:
                group = self.request("POST", "/groups", {
                    "name": "default", "path": "default", "visibility": "private"})
            except GitLabError:
                group = self.request("GET", "/groups/default", missing=True)
                if group is None:
                    raise GitLabError("GITLAB_GROUP_CREATE_FAILED") from None
        if group.get("full_path") != path or not isinstance(group.get("id"), int) or group["id"] <= 0:
            raise GitLabError("GITLAB_GROUP_PATH_MISMATCH")
        return group

    def ensure_project(self, path, create_if_missing, namespace_id=None, display_name=None):
        project = self.request("GET", "/projects/" + quote(path, safe=""), missing=True)
        if project is None:
            if not create_if_missing:
                raise GitLabError("GITLAB_PROJECT_NOT_FOUND")
            namespace_id = namespace_id or config.GITLAB_NAMESPACE_ID
            if not namespace_id:
                raise GitLabError("GITLAB_NAMESPACE_NOT_CONFIGURED")
            try:
                project = self.request("POST", "/projects", {
                    "name": display_name or path.rsplit("/", 1)[-1], "path": path.rsplit("/", 1)[-1],
                    "namespace_id": namespace_id, "visibility": "private",
                    "initialize_with_readme": True, "default_branch": "main"})
            except GitLabError:
                # Recover concurrent create or a POST whose response was lost.
                project = self.request("GET", "/projects/" + quote(path, safe=""), missing=True)
                if project is None:
                    raise GitLabError("GITLAB_PROJECT_CREATE_FAILED") from None
        if project.get("path_with_namespace") != path:
            raise GitLabError("GITLAB_PROJECT_PATH_MISMATCH")
        expected = self.base + "/" + path + ".git"
        if project.get("http_url_to_repo") != expected:
            raise GitLabError("GITLAB_CLONE_URL_MISMATCH")
        return project

    def find_project(self, path):
        """경로로 프로젝트 조회. 없으면 None"""
        return self.request("GET", "/projects/" + quote(path, safe=""), missing=True)

    def list_group_projects(self, group_path, search=None, max_pages=50):
        """그룹 바로 아래(하위 그룹 제외)의 보관(archived)되지 않은 프로젝트 목록. 그룹이 아직 없으면 빈 목록
        simple=true는 marked_for_deletion_* 필드를 빼므로 쓰지 않는다 (삭제 예약 프로젝트 판별에 필요)"""
        query = "include_subgroups=false&archived=false&order_by=path&sort=asc&per_page=100"
        if search:
            query += "&search=" + quote(search, safe="")
        projects = []
        for page in range(1, max_pages + 1):
            items = self.request("GET", f"/groups/{quote(group_path, safe='')}/projects?{query}&page={page}",
                                 missing=page == 1)
            if items is None:
                return []
            if not isinstance(items, list):
                raise GitLabError("GITLAB_PROJECT_LIST_INVALID")
            projects.extend(items)
            if len(items) < 100:
                break
        return projects

    def revoke_named_tokens(self, project_id, name):
        # A lost POST response cannot recover the token value. Revoke by the reserved
        # Notebook ID name before retrying; never log the upstream response.
        ids = []
        page = 1
        while True:
            tokens = self.request("GET", f"/projects/{project_id}/access_tokens?per_page=100&page={page}")
            if not isinstance(tokens, list):
                raise GitLabError("GITLAB_TOKEN_LIST_INVALID")
            ids.extend(t["id"] for t in tokens if t.get("name") == name and not t.get("revoked"))
            if len(tokens) < 100:
                break
            page += 1
        for token_id in ids:
            self.revoke(project_id, token_id)

    def project_token(self, project_id, name, access_level=None, ttl_days=None):
        level, days = token_policy(access_level, ttl_days)
        try:
            token = self.request("POST", f"/projects/{project_id}/access_tokens", {
                "name": name, "scopes": ["write_repository"],
                "access_level": level, "expires_at": (datetime.now(timezone.utc).date() + timedelta(days=days)).isoformat()})
            if not token.get("token") or not token.get("id") or not token.get("expires_at"):
                raise GitLabError("GITLAB_TOKEN_CREATE_FAILED")
        except GitLabError:
            self.revoke_named_tokens(project_id, name)
            raise
        return token

    def _status(self, method, path, body=None):
        """응답 상태 코드만 필요한 호출 (본문은 읽거나 기록하지 않음)"""
        try:
            return requests.request(method, self.base + "/api/v4" + path,
                headers={"PRIVATE-TOKEN": config.GITLAB_API_TOKEN.get_secret_value()},
                json=body, timeout=20, verify=False, allow_redirects=False).status_code
        except requests.RequestException:
            raise GitLabError("GITLAB_CONNECTION_FAILED") from None

    def allow_developer_push(self, project_id, branch, attempts=3):
        """브랜치를 'Developer push·merge 허용, force push 금지' 보호 규칙으로 맞춘다 (재시도해도 안전).
        GitLab은 새 저장소의 기본 브랜치 보호(Maintainer만 push)를 첫 커밋 뒤 Sidekiq에서 비동기로 거는데,
        이미 보호된 브랜치는 건너뛴다. 보호 해제(DELETE)는 그 전에 실행되면 효과가 없으므로,
        우리 규칙을 먼저 걸거나 이미 걸린 기본 보호를 지우고 다시 건다."""
        path = f"/projects/{int(project_id)}/protected_branches"
        body = {"name": branch, "push_access_level": 30, "merge_access_level": 30, "allow_force_push": False}
        for _ in range(attempts):
            status = self._status("POST", path, body)
            if status in {200, 201}:
                return
            if status != 409:
                raise GitLabError("GITLAB_BRANCH_PROTECT_FAILED")
            # 409: 이미 보호됨 (GitLab 기본 보호 또는 이전 시도) → 지우고 다시 건다
            if self._status("DELETE", f"{path}/{quote(branch, safe='')}") not in {204, 200, 404}:
                raise GitLabError("GITLAB_BRANCH_PROTECT_FAILED")
        raise GitLabError("GITLAB_BRANCH_PROTECT_FAILED")

    def revoke(self, project_id, token_id):
        try:
            response = requests.delete(self.base + f"/api/v4/projects/{project_id}/access_tokens/{token_id}",
                headers={"PRIVATE-TOKEN": config.GITLAB_API_TOKEN.get_secret_value()},
                timeout=20, verify=False, allow_redirects=False)
            if response.status_code not in {204, 200, 404}:
                raise GitLabError("GITLAB_TOKEN_REVOKE_FAILED")
        except requests.RequestException:
            raise GitLabError("GITLAB_CONNECTION_FAILED") from None
