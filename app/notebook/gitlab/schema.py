"""Git(GitLab 저장소) 요청·응답 스키마."""
import re
from datetime import datetime

from pydantic import BaseModel, Field, model_validator

from app.notebook.base_schema import Input
from app.notebook.enums import ResourceSource

# NEW: WLM이 만드는 저장소 이름 (소문자·숫자·하이픈 41자 이내)
_NEW_PROJECT_NAME_PATTERN = re.compile(r"[a-z0-9][a-z0-9-]{0,40}")
# EXISTING: GitLab 프로젝트 경로 규칙 (슬래시 불가: 관리 그룹 바로 아래만 사용)
_EXISTING_PROJECT_NAME_PATTERN = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")


class Git(Input):
    """저장소 기본 브랜치를 Workspace 볼륨의 project 디렉터리(/home/jovyan/project 등)에 clone합니다."""
    source: ResourceSource = Field(description="NEW는 새 GitLab 저장소 생성, EXISTING은 GET /api/notebook-repositories에서 available=true인 기존 저장소 사용입니다. volumes[].source와 같은 방식입니다.")
    projectName: str = Field(min_length=1, max_length=255, description="관리 그룹({GITLAB_NAMESPACE_PATH}) 바로 아래 저장소 이름(경로). NEW는 소문자·숫자·하이픈 41자 이내이며 이미 있으면 409, EXISTING은 목록의 projectName을 그대로 사용합니다.", examples=["notebook-test"])

    @model_validator(mode="after")
    def name(self):
        if self.source == ResourceSource.NEW:
            _validate_new_project_name(self.projectName)
        else:
            _validate_existing_project_name(self.projectName)
        return self


class GitDetail(BaseModel):
    source: ResourceSource | None = Field(default=None, description="생성 요청 시 저장소 선택 방식.")
    projectName: str | None = Field(default=None, description="관리 그룹 아래 저장소 이름(경로).")
    repositoryUrl: str | None = Field(default=None, description="clone에 사용하는 GitLab HTTPS 주소.")
    ref: str | None = Field(default=None, description="checkout한 브랜치(저장소 기본 브랜치).")
    directory: str | None = Field(default=None, description="Workspace 볼륨 안의 clone 디렉터리 이름(project 고정).")
    projectId: int | None = Field(default=None, description="GitLab 프로젝트 ID.")
    projectPath: str | None = Field(default=None, description="그룹을 포함한 GitLab 프로젝트 경로.")
    pushEnabled: bool | None = Field(default=None, description="Notebook에 프로젝트 clone/push 인증을 연결했는지 여부. 보호 브랜치 정책은 별도로 적용됩니다.")


class NotebookRepositorySummary(BaseModel):
    projectName: str = Field(description="저장소 이름(경로). 생성 요청에 git.source=EXISTING, git.projectName으로 그대로 넣습니다.", examples=["notebook-test"])
    projectId: int = Field(description="GitLab 프로젝트 ID (참고용).", examples=[42])
    name: str = Field(description="GitLab 프로젝트 표시 이름.")
    projectPath: str = Field(description="그룹을 포함한 GitLab 프로젝트 경로.", examples=["default/notebook-test"])
    description: str | None = Field(default=None, description="GitLab 프로젝트 설명.")
    defaultBranch: str | None = Field(default=None, description="기본 브랜치. Notebook에는 이 브랜치가 clone됩니다. 빈 저장소는 null입니다.")
    webUrl: str | None = Field(default=None, description="GitLab 웹 주소.")
    lastActivityAt: datetime | None = Field(default=None, description="마지막 활동 시각.")
    available: bool = Field(description="새 Notebook을 연결할 수 있는지 여부. 삭제되지 않은 Notebook이 이미 연결돼 있으면 false입니다.")
    notebookId: str | None = Field(default=None, description="이미 연결된 Notebook ID. available=true면 null입니다.")
    reasonCode: str | None = Field(default=None, description="선택 불가 사유 코드(GIT_REPOSITORY_IN_USE, GIT_REPOSITORY_EMPTY). 선택 가능하면 null입니다.")


def _validate_new_project_name(project_name: str) -> None:
    if not _NEW_PROJECT_NAME_PATTERN.fullmatch(project_name):
        raise ValueError("New projectName must be 1-41 lowercase letters, digits or hyphens")


def _validate_existing_project_name(project_name: str) -> None:
    if not _EXISTING_PROJECT_NAME_PATTERN.fullmatch(project_name):
        raise ValueError("Invalid existing projectName")
    if project_name.endswith((".git", ".atom")):
        raise ValueError("Invalid existing projectName")
    if ".." in project_name:
        raise ValueError("Invalid existing projectName")
