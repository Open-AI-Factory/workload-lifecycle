"""관리 GitLab 그룹의 저장소 조회와 '저장소 1개 : Notebook 1개' 규칙.

저장소는 모두 관리 그룹({GITLAB_NAMESPACE_PATH}) 바로 아래에 두고 projectName(경로)으로 식별한다.
"""
import re
from dataclasses import dataclass

from fastapi import HTTPException
from sqlalchemy import select, text

from app.core.config import config
from app.gitlab.client import GitLabClient, GitLabError
from app.notebook.model import Notebook
from app.notebook.enums import NotebookState, ResourceSource
from app.notebook.gitlab_project import GitLabProject


def managed_group_path() -> str:
    """Notebook 저장소를 두는 관리 그룹 경로 (1차년도: default)"""
    path = config.GITLAB_NAMESPACE_PATH
    if not path or not re.fullmatch(r"[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*", path):
        raise HTTPException(503, "GITLAB_NAMESPACE_NOT_CONFIGURED")
    return path


@dataclass(frozen=True)
class RepositoryLinks:
    """삭제되지 않은 Notebook이 연결된 저장소 → Notebook ID.
    경로뿐 아니라 GitLab 프로젝트 ID로도 찾아서, 생성 이후 이름이 바뀐 저장소도 연결된 것으로 본다"""
    by_path: dict[str, str]   # 소문자 저장소 경로 → Notebook ID
    by_id: dict[int, str]     # GitLab 프로젝트 ID → Notebook ID

    def notebook_of(self, project_path: str, project_id: int | None = None) -> str | None:
        """저장소에 연결된 Notebook ID. 프로젝트 ID로 먼저 찾고 없으면 경로로 찾는다"""
        return self.by_id.get(project_id) or self.by_path.get(_path_key(project_path))


def lock_repository(db, project_path: str) -> None:
    """같은 저장소로 동시에 들어온 생성 요청을 직렬화 (트랜잭션 종료 시 해제)"""
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": "notebook-git:" + _path_key(project_path)})


def validate_repository_free(db, project_path: str, project_id: int | None = None) -> None:
    """저장소 1개 : Notebook 1개. 이미 다른 Notebook이 쓰고 있으면 409.
    반드시 lock_repository 이후 같은 트랜잭션에서 호출해야 한다"""
    if _load_repository_links(db).notebook_of(project_path, project_id):
        raise HTTPException(409, "GIT_REPOSITORY_IN_USE")


def find_repository(project_path: str, gitlab: GitLabClient | None = None) -> GitLabProject | None:
    """경로로 GitLab 프로젝트 조회. 없으면 None, GitLab에 연결할 수 없으면 503"""
    try:
        raw = (gitlab or GitLabClient()).find_project(project_path)
    except GitLabError:
        raise HTTPException(503, "GITLAB_UNAVAILABLE") from None
    return None if raw is None else GitLabProject(raw)


def validate_repository(source: str, project: GitLabProject | None) -> None:
    """생성 요청 시점 저장소 검증. project는 find_repository로 조회한 결과(없으면 None)"""
    if source == ResourceSource.NEW:
        _validate_new_repository(project)
        return
    _validate_existing_repository(project)


def _validate_new_repository(project: GitLabProject | None) -> None:
    """NEW: 같은 경로가 이미 있으면 409 (기존 저장소는 EXISTING으로 선택해야 한다)"""
    if project is not None:
        raise HTTPException(409, "GIT_REPOSITORY_ALREADY_EXISTS")


def _validate_existing_repository(project: GitLabProject | None) -> None:
    """EXISTING: 있어야 하고(404), 보관·삭제 예약되지 않아야 하며(400), clone할 커밋이 있어야 한다(409)"""
    if project is None:
        raise HTTPException(404, "GIT_REPOSITORY_NOT_FOUND")
    if project.is_archived:
        raise HTTPException(400, "GIT_REPOSITORY_NOT_ALLOWED")
    if project.is_pending_deletion:
        raise HTTPException(400, "GIT_REPOSITORY_NOT_ALLOWED")
    if project.is_empty:
        raise HTTPException(409, "GIT_REPOSITORY_EMPTY")


def list_repositories(db, search: str | None = None, gitlab: GitLabClient | None = None) -> list[dict]:
    """관리 그룹의 저장소 목록 (생성 화면에서 EXISTING 저장소 선택용).
    삭제 예약된 저장소는 GitLab 화면처럼 숨기고, 고를 수 없는 저장소는 available=false와 reasonCode로 알린다"""
    projects = _list_group_projects(managed_group_path(), search, gitlab)
    links = _load_repository_links(db)
    return [_repository_item(project, links.notebook_of(project.full_path, project.id))
            for project in projects if not project.is_pending_deletion]


def _list_group_projects(group_path: str, search: str | None, gitlab: GitLabClient | None) -> list[GitLabProject]:
    """관리 그룹 바로 아래의 보관되지 않은 프로젝트. GitLab에 연결할 수 없으면 503"""
    try:
        raw_projects = (gitlab or GitLabClient()).list_group_projects(group_path, search)
    except GitLabError:
        raise HTTPException(503, "GITLAB_UNAVAILABLE") from None
    return [GitLabProject(raw) for raw in raw_projects]


def _repository_item(project: GitLabProject, notebook_id: str | None) -> dict:
    """목록 응답 한 건. projectName은 생성 요청의 git.projectName에 그대로 넣는 값"""
    reason = _unavailable_reason(project, notebook_id)
    return {"projectName": project.path, "projectId": project.id, "name": project.name,
            "projectPath": project.full_path, "description": project.description,
            "defaultBranch": project.default_branch, "webUrl": project.web_url,
            "lastActivityAt": project.last_activity_at,
            "available": reason is None, "notebookId": notebook_id or None, "reasonCode": reason}


def _unavailable_reason(project: GitLabProject, notebook_id: str | None) -> str | None:
    """고를 수 없는 이유. 다른 Notebook이 쓰는 중(1:1 규칙)이거나 커밋이 없어 clone할 수 없음"""
    if notebook_id:
        return "GIT_REPOSITORY_IN_USE"
    if project.is_empty:
        return "GIT_REPOSITORY_EMPTY"
    return None


def _load_repository_links(db) -> RepositoryLinks:
    """삭제되지 않은 Notebook의 spec.git에서 저장소 경로·프로젝트 ID를 모은다"""
    by_path, by_id = {}, {}
    for row in db.scalars(select(Notebook).where(Notebook.state != NotebookState.DELETED)).all():
        git = (row.spec or {}).get("git") or {}
        if git.get("projectPath"):
            by_path[_path_key(git["projectPath"])] = row.id
        if git.get("projectId"):
            by_id[git["projectId"]] = row.id
    return RepositoryLinks(by_path, by_id)


def _path_key(path: str) -> str:
    """GitLab 경로는 대소문자를 구분하지 않으므로 비교·잠금 키는 소문자로 통일"""
    return path.lower()
