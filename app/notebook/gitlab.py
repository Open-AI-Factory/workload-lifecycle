"""Notebook의 GitLab 연결 준비(provision)·정리(cleanup) (reconcile에서 호출).

저장소(필요하면 관리 그룹까지) 확인·생성, 브랜치 push 허용, Notebook별 프로젝트 액세스 토큰 발급과
그 토큰을 담은 Git Secret 관리를 한다. Secret 구조(라벨·annotation·data 키)는 git_secret.py에 있다.
"""
from app.core.config import config
from app.gitlab.client import GitLabClient, GitLabError, token_policy
from app.notebook.client import NotebookClient
from app.notebook.errors import NotebookOperationError
from app.notebook.git_secret import GitCredentialSecret, git_secret_manifest
from app.notebook.model import Notebook


def provision(row: Notebook, client: NotebookClient, gitlab: GitLabClient | None = None) -> None:
    """GitLab 연결 준비. 재시도해도 안전하다 (이미 있는 저장소·Secret은 확인만 한다)"""
    git = row.spec.get("git") or {}
    if not git.get("projectName"):
        return                                    # Git 연결이 없는 Notebook
    policy = token_policy(git.get("tokenAccessLevel"), git.get("tokenTtlDays"))   # 정책이 없으면 아무것도 만들기 전에 실패
    api = gitlab or GitLabClient()
    project = _ensure_project(row, api, git)
    ref = _clone_ref(git, project)
    _allow_push_if_created(api, git, project["id"], ref)
    _ensure_git_secret(row, client, api, project["id"], policy)
    _record_project(row, git, project["id"], ref)


def _ensure_project(row: Notebook, api: GitLabClient, git: dict) -> dict:
    """관리 그룹과 저장소를 확인하고(NEW면 없을 때 생성) GitLab 프로젝트를 돌려준다"""
    group_path = git.get("groupPath") or git["projectPath"].rsplit("/", 1)[0]
    group = api.ensure_group(group_path, git.get("createGroupIfMissing", False))
    _validate_managed_group(group)
    project = api.ensure_project(git["projectPath"], git["createIfMissing"], namespace_id=group["id"],
                                 display_name=row.spec.get("displayName"))
    _validate_selected_project(git, project)
    return project


def _validate_managed_group(group: dict) -> None:
    """관리 그룹 ID(GITLAB_NAMESPACE_ID)가 설정돼 있으면 그 그룹이어야 한다. 아니면 GITLAB_NAMESPACE_MISMATCH"""
    if not config.GITLAB_NAMESPACE_ID:
        return
    if group["id"] != config.GITLAB_NAMESPACE_ID:
        raise GitLabError("GITLAB_NAMESPACE_MISMATCH")


def _validate_selected_project(git: dict, project: dict) -> None:
    """EXISTING: 요청 시점에 목록에서 고른 프로젝트(projectId)가 아직 그 경로에 있어야 한다.
    생성 요청 이후 이름 변경·이동돼 같은 경로가 다른 프로젝트를 가리키면 GITLAB_PROJECT_PATH_MISMATCH. NEW는 projectId가 없다"""
    if not git.get("projectId"):
        return
    if project["id"] != git["projectId"]:
        raise GitLabError("GITLAB_PROJECT_PATH_MISMATCH")


def _clone_ref(git: dict, project: dict) -> str:
    """clone할 브랜치. 요청에 없으면 저장소 기본 브랜치(빈 저장소면 main)"""
    return git.get("ref") or project.get("default_branch") or "main"


def _allow_push_if_created(api: GitLabClient, git: dict, project_id: int, ref: str) -> None:
    """WLM이 만든 저장소(NEW)만 브랜치에 Developer push를 허용한다. EXISTING 저장소의 보호 규칙은 건드리지 않는다"""
    if not git.get("createIfMissing"):
        return
    api.allow_developer_push(project_id, ref)


def _ensure_git_secret(row: Notebook, client: NotebookClient, api: GitLabClient, project_id: int,
                       policy: tuple[int, int]) -> None:
    """Git Secret이 없으면 토큰을 발급해 만들고, 있으면 그대로 써도 되는지 확인한다"""
    secret = client.read_secret(row.namespace, row.spec["git"]["credentialSecret"])
    if secret is None:
        _create_git_secret(row, client, api, project_id, policy)
        return
    _validate_reusable_secret(secret, row, project_id)


def _record_project(row: Notebook, git: dict, project_id: int, ref: str) -> None:
    """확정된 projectId·ref를 spec.git에 기록한다 (JSON 컬럼이라 새 dict로 바꿔 넣어야 변경이 저장된다)"""
    row.spec = {**row.spec, "git": {**git, "ref": ref, "projectId": project_id}}


def _create_git_secret(row: Notebook, client: NotebookClient, api: GitLabClient, project_id: int,
                       policy: tuple[int, int]) -> None:
    """이 Notebook 이름으로 발급된 이전 토큰을 폐기하고, 새 토큰을 발급해 Secret에 담는다"""
    access_level, ttl_days = policy
    api.revoke_named_tokens(project_id, row.id)
    token = api.project_token(project_id, row.id, access_level=access_level, ttl_days=ttl_days)
    secret_name = row.spec["git"]["credentialSecret"]
    try:
        client.create_secret(row.namespace, git_secret_manifest(secret_name, row.id, project_id, token))
    except Exception:
        if not _recover_secret_after_create_failure(row, client, api, project_id, token):
            raise


def _recover_secret_after_create_failure(row: Notebook, client: NotebookClient, api: GitLabClient,
                                         project_id: int, token: dict) -> bool:
    """Secret 생성 요청이 실패로 끝났지만 실제로는 저장됐을 수 있다(응답만 유실). 다시 조회해서 판단한다.
    - Secret이 없음: 방금 발급한 토큰을 폐기하고 False (생성 실패를 그대로 올림)
    - 쓸 수 없는 Secret: 토큰을 폐기하고 검사 오류를 올림
    - 쓸 수 있는 Secret: 저장된 것으로 보고 True. 다른 토큰이 담겨 있으면 방금 발급한 토큰만 폐기
    재조회 자체가 실패하면 저장 여부를 알 수 없어 토큰을 폐기하지 않고 예외를 올린다
    (토큰 이름이 Notebook ID라 다음 재시도·삭제 때 revoke_named_tokens가 정리한다)"""
    saved = client.read_secret(row.namespace, row.spec["git"]["credentialSecret"])
    if saved is None:
        api.revoke(project_id, token["id"])
        return False
    try:
        _validate_reusable_secret(saved, row, project_id)
    except Exception:
        api.revoke(project_id, token["id"])
        raise
    if saved.token_id != token["id"]:
        api.revoke(project_id, token["id"])
    return True


def _validate_reusable_secret(secret: GitCredentialSecret, row: Notebook, project_id: int) -> None:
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


def cleanup(row: Notebook, client: NotebookClient, gitlab: GitLabClient | None = None) -> None:
    """GitLab 연결 정리: 이 Notebook의 토큰 폐기 → Git Secret 삭제. 저장소는 지우지 않는다.
    폐기에 실패하면 Secret을 남겨 다음 주기에 다시 시도한다 (재시도해도 안전)"""
    git = row.spec.get("git") or {}
    if not git.get("projectName"):
        return                                    # Git 연결이 없는 Notebook
    secret = client.read_secret(row.namespace, git["credentialSecret"])
    _validate_secret_owner(secret, row)
    _revoke_notebook_tokens(row, gitlab or GitLabClient(), git, secret)
    if secret is not None:
        client.delete_secret(row.namespace, git["credentialSecret"])


def _validate_secret_owner(secret: GitCredentialSecret | None, row: Notebook) -> None:
    """Secret이 남아 있으면 이 Notebook 것이어야 한다. 다른 Notebook의 Secret·토큰은 건드리지 않는다"""
    if secret is None:
        return
    if not secret.is_owned_by(row.id):
        raise NotebookOperationError("GIT_CREDENTIAL_ACCESS_DENIED")


def _revoke_notebook_tokens(row: Notebook, api: GitLabClient, git: dict, secret: GitCredentialSecret | None) -> None:
    """이 Notebook의 토큰을 폐기한다. Secret에 토큰 ID가 온전히 남아 있으면 그 토큰부터 폐기하고,
    이름(Notebook ID)으로 발급된 토큰도 모두 폐기한다. Secret이 없거나 라벨·annotation이 망가져도 토큰이 남지 않는다"""
    if _has_revocable_token(secret):
        api.revoke(secret.project_id, secret.token_id)
    project_id = _token_project_id(api, git, secret)
    if project_id is None:
        return                                    # 저장소가 이미 지워져 토큰도 함께 사라짐
    api.revoke_named_tokens(project_id, row.id)


def _has_revocable_token(secret: GitCredentialSecret | None) -> bool:
    if secret is None:
        return False
    return secret.is_revocable


def _token_project_id(api: GitLabClient, git: dict, secret: GitCredentialSecret | None) -> int | None:
    """토큰을 발급한 GitLab 프로젝트 ID. Secret 라벨 → spec.git.projectId → 저장소 경로 조회 순으로 찾는다. 저장소가 없으면 None"""
    labeled = secret.project_id if secret is not None else None
    if labeled is not None:
        return labeled
    if git.get("projectId"):
        return git["projectId"]
    return _find_project_id(api, git["projectPath"])


def _find_project_id(api: GitLabClient, project_path: str) -> int | None:
    try:
        return api.ensure_project(project_path, False)["id"]
    except GitLabError as error:
        if error.code == "GITLAB_PROJECT_NOT_FOUND":
            return None
        raise
