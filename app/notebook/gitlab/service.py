"""GitLab 저장소 API 처리: 저장소 목록·조회, 생성 요청 시 저장소 예약 (HTTP 요청 스레드)."""
import re

from fastapi import HTTPException

from app.core.config import config
from app.gitlab.client import GitLabClient
from app.gitlab.client_exception import GitLabError
from app.gitlab.project import GitLabProject
from app.notebook.exception import unavailable_as_503
from app.notebook.gitlab.mapper import to_repository_summary
from app.notebook.gitlab.repository import GitLabRepository
from app.notebook.gitlab.validator import validate_project_free


class GitLabService:
    def __init__(self, repo: GitLabRepository):
        self.repo = repo


    def managed_group_path(self) -> str:
        """Notebook 저장소를 두는 관리 그룹 경로 (1차년도: default)"""
        path = config.GITLAB_NAMESPACE_PATH
        if not path or not re.fullmatch(r"[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*", path):
            raise HTTPException(503, "GITLAB_NAMESPACE_NOT_CONFIGURED")
        return path


    @unavailable_as_503("GITLAB_UNAVAILABLE", errors=(GitLabError,))
    def find_project(self, project_path: str, gitlab: GitLabClient | None = None) -> GitLabProject | None:
        """경로로 GitLab 프로젝트 조회. 없으면 None, GitLab에 연결할 수 없으면 503"""
        raw = (gitlab or GitLabClient()).find_project(project_path)
        return None if raw is None else GitLabProject(raw)


    def reserve_project(self, project_path: str, project_id: int | None = None) -> None:
        """생성 트랜잭션 안에서 저장소를 잠그고, 다른 Notebook이 쓰고 있지 않은지 확인한다 (저장소 1개 : Notebook 1개).
        잠금이 먼저여야 같은 저장소로 동시에 들어온 요청이 둘 다 통과하지 않는다"""
        self.repo.lock_project(project_path)
        validate_project_free(self.repo.get_project_links(), project_path, project_id)


    def list_repositories(self, search: str | None = None, gitlab: GitLabClient | None = None) -> list[dict]:
        """저장소 목록 API: 관리 그룹의 저장소 목록 (생성 화면에서 EXISTING 저장소 선택용).
        삭제 예약된 저장소는 GitLab 화면처럼 숨기고, 고를 수 없는 저장소는 available=false와 reasonCode로 알린다"""
        projects = self._list_group_projects(self.managed_group_path(), search, gitlab)
        links = self.repo.get_project_links()
        return [to_repository_summary(project, links.notebook_of(project.full_path, project.id))
                for project in projects if not project.is_pending_deletion]


    @unavailable_as_503("GITLAB_UNAVAILABLE", errors=(GitLabError,))
    def _list_group_projects(self, group_path: str, search: str | None, gitlab: GitLabClient | None) -> list[GitLabProject]:
        """관리 그룹 바로 아래의 보관되지 않은 프로젝트. GitLab에 연결할 수 없으면 503"""
        raw_projects = (gitlab or GitLabClient()).list_group_projects(group_path, search)
        return [GitLabProject(raw) for raw in raw_projects]
