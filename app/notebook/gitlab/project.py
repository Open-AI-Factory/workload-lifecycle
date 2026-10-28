"""GitLab 프로젝트(저장소) 조회 결과.

GitLab API가 돌려준 프로젝트 dict에서 경로·기본 브랜치·보관·삭제 예약 여부를 읽는 일은 이 클래스에서만 한다.
NotebookPvc(volume/pvc.py)·GitCredentialSecret(gitlab/secret.py)과 같은 방식이다.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class GitLabProject:
    raw: dict   # GitLab API가 돌려준 프로젝트 원본

    @property
    def id(self) -> int:
        return self.raw["id"]

    @property
    def full_path(self) -> str:
        """관리 그룹을 포함한 전체 경로 (GitLab의 실제 대소문자). 예: default/notebook-test"""
        return self.raw["path_with_namespace"]

    @property
    def path(self) -> str:
        """관리 그룹 아래 저장소 경로 (생성 요청의 projectName)"""
        return self.raw.get("path") or self.full_path.rsplit("/", 1)[-1]

    @property
    def name(self) -> str:
        """화면 표시 이름. 없으면 경로"""
        return self.raw.get("name") or self.full_path.rsplit("/", 1)[-1]

    @property
    def default_branch(self) -> str | None:
        return self.raw.get("default_branch")

    @property
    def description(self) -> str | None:
        return self.raw.get("description")

    @property
    def web_url(self) -> str | None:
        return self.raw.get("web_url")

    @property
    def last_activity_at(self) -> str | None:
        return self.raw.get("last_activity_at")

    @property
    def is_empty(self) -> bool:
        """커밋이 없어 기본 브랜치가 없는 저장소 (clone할 수 없음)"""
        return not self.default_branch

    @property
    def is_archived(self) -> bool:
        return bool(self.raw.get("archived"))

    @property
    def is_pending_deletion(self) -> bool:
        """GitLab EE 지연 삭제로 '삭제 예약'된 프로젝트인지.
        삭제 예약되면 marked_for_deletion_at/on이 채워지고 경로가 '<path>-deletion_scheduled-<id>'로 바뀐다"""
        if self.raw.get("marked_for_deletion_at"):
            return True
        if self.raw.get("marked_for_deletion_on"):
            return True
        return self.path.endswith(f"-deletion_scheduled-{self.raw.get('id')}")
