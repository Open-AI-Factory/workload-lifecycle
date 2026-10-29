"""GitLab REST API(v4) 호출.

GitLab API를 부르고 결과를 확인하는 일만 한다. 어떤 그룹을 만들어도 되는지, 토큰 권한·유효기간을 얼마로 할지 같은
업무 정책은 호출하는 도메인(예: notebook/gitlab)이 정해서 인자로 넘긴다.
"""
from datetime import datetime, timezone, timedelta
from urllib.parse import quote, urlsplit
import requests

from app.core.config import config
from app.gitlab.client_exception import GitLabError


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
        """그룹 조회. 없고 create_if_missing이면 private 최상위 그룹으로 만든다 (하위 그룹은 만들지 않는다).
        만들어도 되는 그룹인지는 호출하는 쪽이 정한다"""
        group = self.request("GET", "/groups/" + quote(path, safe=""), missing=True)
        if group is None:
            if not create_if_missing or "/" in path:
                raise GitLabError("GITLAB_GROUP_NOT_FOUND")
            try:
                group = self.request("POST", "/groups", {"name": path, "path": path, "visibility": "private"})
            except GitLabError:
                # 동시에 만들었거나 POST 응답만 유실된 경우: 다시 조회해서 있으면 그대로 쓴다
                group = self.request("GET", "/groups/" + quote(path, safe=""), missing=True)
                if group is None:
                    raise GitLabError("GITLAB_GROUP_CREATE_FAILED") from None
        if group.get("full_path") != path or not isinstance(group.get("id"), int) or group["id"] <= 0:
            raise GitLabError("GITLAB_GROUP_PATH_MISMATCH")
        return group

    def ensure_project(self, path, create_if_missing, namespace_id=None, display_name=None):
        """프로젝트 조회. 없고 create_if_missing이면 namespace_id 그룹 아래에 private·main 브랜치·README로 만든다"""
        project = self.request("GET", "/projects/" + quote(path, safe=""), missing=True)
        if project is None:
            if not create_if_missing:
                raise GitLabError("GITLAB_PROJECT_NOT_FOUND")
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
        """name으로 발급된 프로젝트 액세스 토큰을 모두 폐기한다.
        발급(POST) 응답을 잃으면 토큰 값을 다시 알 수 없으므로, 재시도 전에 이름으로 찾아 정리한다 (응답 본문은 기록하지 않음)"""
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

    def project_token(self, project_id, name, access_level, ttl_days):
        """write_repository 권한의 프로젝트 액세스 토큰 발급. 권한(access_level)·유효기간(ttl_days)은 호출하는 쪽 정책.
        발급이 실패하면 같은 이름의 토큰을 정리하고 오류를 올린다"""
        try:
            token = self.request("POST", f"/projects/{project_id}/access_tokens", {
                "name": name, "scopes": ["write_repository"],
                "access_level": access_level,
                "expires_at": (datetime.now(timezone.utc).date() + timedelta(days=ttl_days)).isoformat()})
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
