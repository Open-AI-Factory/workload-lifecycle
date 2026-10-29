"""GitLab 매핑: 프로젝트 → 저장소 목록 응답(NotebookRepositorySummary), Git 요청 → 저장할 spec.git."""
from app.core.config import config
from app.notebook.enums import ResourceSource
from app.notebook.gitlab.project import GitLabProject
from app.notebook.gitlab.schema import Git

# Workspace 볼륨 안의 clone 디렉터리 (요청으로 받지 않고 고정)
GIT_DIRECTORY = "project"
# NEW 저장소를 만들 때 그룹이 없으면 함께 만들어도 되는 관리 그룹 (1차년도 기본값)
_CREATABLE_GROUP = "default"


def to_repository_summary(project: GitLabProject, notebook_id: str | None) -> dict:
    """목록 응답 한 건. projectName은 생성 요청의 git.projectName에 그대로 넣는 값"""
    reason = _unavailable_reason(project, notebook_id)
    return {"projectName": project.path, "projectId": project.id, "name": project.name,
            "projectPath": project.full_path, "description": project.description,
            "defaultBranch": project.default_branch, "webUrl": project.web_url,
            "lastActivityAt": project.last_activity_at,
            "available": reason is None, "notebookId": notebook_id or None, "reasonCode": reason}


def to_git_spec(git_request: Git, project: GitLabProject | None, group_path: str, notebook_id: str,
                token_policy: tuple[int, int]) -> dict:
    """Git 요청 → 저장할 spec.git. project는 EXISTING이면 검증한 GitLab 프로젝트, NEW면 None.
    groupPath 이후 필드는 provision(reconcile)이 쓰는 내부 처리용"""
    access_level, ttl_days = token_policy
    new = git_request.source == ResourceSource.NEW
    git = git_request.model_dump(exclude_none=True)
    if project is not None:
        path = project.full_path   # GitLab의 실제 대소문자 경로
        git.update(projectId=project.id, ref=project.default_branch)
    else:
        path = f"{group_path}/{git_request.projectName}"   # ref는 provision에서 기본 브랜치로 채움
    git.update(projectName=path.rsplit("/", 1)[-1], projectPath=path, directory=GIT_DIRECTORY,
               repositoryUrl=config.GITLAB_URL.rstrip("/") + "/" + path + ".git",
               credentialSecret=notebook_id + "-git", pushEnabled=True,
               groupPath=group_path, createIfMissing=new, createGroupIfMissing=new and group_path == _CREATABLE_GROUP,
               tokenAccessLevel=access_level, tokenTtlDays=ttl_days)
    return git


def _unavailable_reason(project: GitLabProject, notebook_id: str | None) -> str | None:
    """고를 수 없는 이유. 다른 Notebook이 쓰는 중(1:1 규칙)이거나 커밋이 없어 clone할 수 없음"""
    if notebook_id:
        return "GIT_REPOSITORY_IN_USE"
    if project.is_empty:
        return "GIT_REPOSITORY_EMPTY"
    return None
