"""GitLab 프로젝트 → 저장소 목록 응답(NotebookRepositorySummary) 매핑."""
from app.notebook.gitlab.project import GitLabProject


def to_repository_summary(project: GitLabProject, notebook_id: str | None) -> dict:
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
