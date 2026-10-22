"""관리 GitLab 그룹의 저장소 조회와 '저장소 1개 : Notebook 1개' 규칙.

저장소는 모두 관리 그룹({GITLAB_NAMESPACE_PATH}) 바로 아래에 두고 projectName(경로)으로 식별한다.
"""
import re

from fastapi import HTTPException
from sqlalchemy import select, text

from app.core.config import config
from app.gitlab.client import GitLabClient, GitLabError
from app.notebook.model import Notebook
from app.notebook.enums import NotebookState, ResourceSource


def managed_group_path() -> str:
    """Notebook 저장소를 두는 관리 그룹 경로 (1차년도: default)"""
    path = config.GITLAB_NAMESPACE_PATH
    if not path or not re.fullmatch(r"[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*", path):
        raise HTTPException(503, "GITLAB_NAMESPACE_NOT_CONFIGURED")
    return path


def _key(path: str) -> str:
    # GitLab 경로는 대소문자를 구분하지 않으므로 비교·잠금 키는 소문자로 통일
    return path.lower()


def linked_notebooks(db) -> dict:
    """삭제되지 않은 Notebook이 연결된 저장소 → Notebook ID.
    키: ("path", 소문자 경로) / ("id", GitLab 프로젝트 ID). 이름이 바뀐 저장소도 ID로 찾는다."""
    links = {}
    for row in db.scalars(select(Notebook).where(Notebook.state != NotebookState.DELETED)).all():
        git = (row.spec or {}).get("git") or {}
        if git.get("projectPath"):
            links[("path", _key(git["projectPath"]))] = row.id
        if git.get("projectId"):
            links[("id", git["projectId"])] = row.id
    return links


def find_linked_notebook(links: dict, project_path: str, project_id: int | None = None) -> str | None:
    return (project_id is not None and links.get(("id", project_id))) or links.get(("path", _key(project_path)))


def lock_repository(db, project_path: str) -> None:
    """같은 저장소로 동시에 들어온 생성 요청을 직렬화 (트랜잭션 종료 시 해제)"""
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": "notebook-git:" + _key(project_path)})


def ensure_repository_free(db, project_path: str, project_id: int | None = None) -> None:
    """저장소 1개 : Notebook 1개. 반드시 lock_repository 이후 같은 트랜잭션에서 호출"""
    if find_linked_notebook(linked_notebooks(db), project_path, project_id):
        raise HTTPException(409, "GIT_REPOSITORY_IN_USE")


def pending_deletion(project: dict) -> bool:
    """GitLab EE 지연 삭제로 '삭제 예약'된 프로젝트인지.
    삭제 예약 시 marked_for_deletion_at/on이 채워지고 경로가 '<path>-deletion_scheduled-<id>'로 바뀐다."""
    if project.get("marked_for_deletion_at") or project.get("marked_for_deletion_on"):
        return True
    path = project.get("path") or (project.get("path_with_namespace") or "").rsplit("/", 1)[-1]
    return path.endswith(f"-deletion_scheduled-{project.get('id')}")


def check_repository(source: str, project_name: str, group_path: str, gitlab=None) -> dict | None:
    """생성 요청 시점 검증. EXISTING이면 GitLab 프로젝트, NEW면 None 반환
    - NEW: 같은 경로가 이미 있으면 409 (기존 저장소는 EXISTING으로 선택)
    - EXISTING: 없으면 404, 보관·삭제 예약됐으면 400, 커밋이 없으면(clone 불가) 409"""
    try:
        project = (gitlab or GitLabClient()).find_project(f"{group_path}/{project_name}")
    except GitLabError:
        raise HTTPException(503, "GITLAB_UNAVAILABLE") from None
    if source == ResourceSource.NEW:
        if project is not None:
            raise HTTPException(409, "GIT_REPOSITORY_ALREADY_EXISTS")
        return None
    if project is None:
        raise HTTPException(404, "GIT_REPOSITORY_NOT_FOUND")
    if project.get("archived") or pending_deletion(project):
        raise HTTPException(400, "GIT_REPOSITORY_NOT_ALLOWED")
    if not project.get("default_branch"):
        raise HTTPException(409, "GIT_REPOSITORY_EMPTY")
    return project


def list_repositories(db, search: str | None = None, gitlab=None) -> list[dict]:
    group_path = managed_group_path()
    try:
        projects = (gitlab or GitLabClient()).list_group_projects(group_path, search)
    except GitLabError:
        raise HTTPException(503, "GITLAB_UNAVAILABLE") from None
    links = linked_notebooks(db)
    result = []
    for p in projects:
        if pending_deletion(p):   # 삭제 예약된 저장소는 GitLab 화면처럼 목록에서 숨김
            continue
        notebook_id = find_linked_notebook(links, p["path_with_namespace"], p.get("id"))
        reason = ("GIT_REPOSITORY_IN_USE" if notebook_id
                  else "GIT_REPOSITORY_EMPTY" if not p.get("default_branch") else None)
        result.append({
            "projectName": p.get("path") or p["path_with_namespace"].rsplit("/", 1)[-1],
            "projectId": p["id"],
            "name": p.get("name") or p["path_with_namespace"].rsplit("/", 1)[-1],
            "projectPath": p["path_with_namespace"],
            "description": p.get("description"),
            "defaultBranch": p.get("default_branch"),
            "webUrl": p.get("web_url"),
            "lastActivityAt": p.get("last_activity_at"),
            "available": reason is None,
            "notebookId": notebook_id or None,
            "reasonCode": reason,
        })
    return result
