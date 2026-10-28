"""저장소(GitLab 프로젝트) ↔ Notebook 연결 정보. '저장소 1개 : Notebook 1개' 규칙 판단에 쓴다."""
from dataclasses import dataclass


@dataclass(frozen=True)
class ProjectLinks:
    """삭제되지 않은 Notebook이 연결된 저장소 → Notebook ID.
    경로뿐 아니라 GitLab 프로젝트 ID로도 찾아서, 생성 이후 이름이 바뀐 저장소도 연결된 것으로 본다"""
    by_path: dict[str, str]   # 소문자 저장소 경로 → Notebook ID
    by_id: dict[int, str]     # GitLab 프로젝트 ID → Notebook ID

    def notebook_of(self, project_path: str, project_id: int | None = None) -> str | None:
        """저장소에 연결된 Notebook ID. 프로젝트 ID로 먼저 찾고 없으면 경로로 찾는다"""
        return self.by_id.get(project_id) or self.by_path.get(project_path_key(project_path))


def project_path_key(path: str) -> str:
    """GitLab 경로는 대소문자를 구분하지 않으므로 비교·잠금 키는 소문자로 통일"""
    return path.lower()
