"""GitLab 연결 규칙 검증. I/O 없이 받은 값만 보고 판단한다 (조회는 service·provisioner가 한다).

- 생성 요청 시점(API): 저장소 NEW·EXISTING 규칙, 저장소 1:1 규칙 → HTTPException
- reconcile 시점(provisioner): 토큰 정책·관리 그룹·선택한 프로젝트·Git Secret 규칙 → NotebookOperationError
"""
from fastapi import HTTPException

from app.core.config import config
from app.gitlab.project import GitLabProject
from app.notebook.enums import ResourceSource
from app.notebook.exception import NotebookOperationError
from app.notebook.gitlab.links import ProjectLinks
from app.notebook.gitlab.secret import GitCredentialSecret
from app.notebook.gitlab.spec import GitSpec
from app.notebook.notebook.model import Notebook


def validate_project(source: str, project: GitLabProject | None) -> None:
    """생성 요청 시점 저장소 검증. project는 경로로 조회한 결과(없으면 None)"""
    if source == ResourceSource.NEW:
        _validate_new_project(project)
        return
    _validate_existing_project(project)


def validate_project_free(links: ProjectLinks, project_path: str, project_id: int | None = None) -> None:
    """저장소 1개 : Notebook 1개. 이미 다른 Notebook이 쓰고 있으면 409"""
    if links.notebook_of(project_path, project_id):
        raise HTTPException(409, "GIT_REPOSITORY_IN_USE")


def validate_token_policy(access_level: int, ttl_days: int) -> None:
    """Notebook 토큰 정책: 권한은 Developer(30)·Maintainer(40), 유효기간은 1~365일. 아니면 GITLAB_TOKEN_POLICY_NOT_CONFIGURED"""
    if access_level not in {30, 40}:
        raise NotebookOperationError("GITLAB_TOKEN_POLICY_NOT_CONFIGURED")
    if not isinstance(ttl_days, int):
        raise NotebookOperationError("GITLAB_TOKEN_POLICY_NOT_CONFIGURED")
    if not 1 <= ttl_days <= 365:
        raise NotebookOperationError("GITLAB_TOKEN_POLICY_NOT_CONFIGURED")


def validate_managed_group(group: dict) -> None:
    """관리 그룹 ID(GITLAB_NAMESPACE_ID)가 설정돼 있으면 그 그룹이어야 한다. 아니면 GITLAB_NAMESPACE_MISMATCH"""
    if not config.GITLAB_NAMESPACE_ID:
        return
    if group["id"] != config.GITLAB_NAMESPACE_ID:
        raise NotebookOperationError("GITLAB_NAMESPACE_MISMATCH")


def validate_selected_project(git: GitSpec, project: dict) -> None:
    """EXISTING: 요청 시점에 목록에서 고른 프로젝트(projectId)가 아직 그 경로에 있어야 한다.
    생성 요청 이후 이름 변경·이동돼 같은 경로가 다른 프로젝트를 가리키면 GITLAB_PROJECT_PATH_MISMATCH. NEW는 projectId가 없다"""
    if not git.project_id:
        return
    if project["id"] != git.project_id:
        raise NotebookOperationError("GITLAB_PROJECT_PATH_MISMATCH")


def validate_reusable_secret(secret: GitCredentialSecret, row: Notebook, project_id: int) -> None:
    """이미 있는 Git Secret을 그대로 써도 되는지 확인. 이 Notebook·이 프로젝트 것이고, 토큰 정보가 온전하며 만료 전이어야 한다"""
    if not secret.is_owned_by(row.id):
        raise NotebookOperationError("GIT_CREDENTIAL_ACCESS_DENIED")
    if not secret.is_for_project(project_id):
        raise NotebookOperationError("GIT_CREDENTIAL_ACCESS_DENIED")
    if not secret.has_token:
        raise NotebookOperationError("GIT_CREDENTIAL_INVALID")
    if not secret.has_askpass:
        raise NotebookOperationError("GIT_CREDENTIAL_INVALID")
    if secret.token_id is None:
        raise NotebookOperationError("GIT_CREDENTIAL_INVALID")
    if secret.expires_at is None:
        raise NotebookOperationError("GIT_CREDENTIAL_INVALID")
    if secret.is_expired:
        raise NotebookOperationError("GIT_CREDENTIAL_EXPIRED")


def validate_notebook_secret(secret: GitCredentialSecret | None, row: Notebook) -> None:
    """Notebook CR 생성 직전: provision이 만든 Git Secret이 있고, 이 Notebook 것이며, askpass 스크립트가 있어야 한다"""
    if secret is None:
        raise NotebookOperationError("GIT_CREDENTIAL_ACCESS_DENIED")
    if not secret.is_owned_by(row.id):
        raise NotebookOperationError("GIT_CREDENTIAL_ACCESS_DENIED")
    if not secret.has_askpass:
        raise NotebookOperationError("GIT_CREDENTIAL_INVALID")


def validate_secret_owner(secret: GitCredentialSecret | None, row: Notebook) -> None:
    """Secret이 남아 있으면 이 Notebook 것이어야 한다. 다른 Notebook의 Secret·토큰은 건드리지 않는다"""
    if secret is None:
        return
    if not secret.is_owned_by(row.id):
        raise NotebookOperationError("GIT_CREDENTIAL_ACCESS_DENIED")


def _validate_new_project(project: GitLabProject | None) -> None:
    """NEW: 같은 경로가 이미 있으면 409 (기존 저장소는 EXISTING으로 선택해야 한다)"""
    if project is not None:
        raise HTTPException(409, "GIT_REPOSITORY_ALREADY_EXISTS")


def _validate_existing_project(project: GitLabProject | None) -> None:
    """EXISTING: 있어야 하고(404), 보관·삭제 예약되지 않아야 하며(400), clone할 커밋이 있어야 한다(409)"""
    if project is None:
        raise HTTPException(404, "GIT_REPOSITORY_NOT_FOUND")
    if project.is_archived:
        raise HTTPException(400, "GIT_REPOSITORY_NOT_ALLOWED")
    if project.is_pending_deletion:
        raise HTTPException(400, "GIT_REPOSITORY_NOT_ALLOWED")
    if project.is_empty:
        raise HTTPException(409, "GIT_REPOSITORY_EMPTY")
