"""DB에 저장된 Notebook spec의 Git 연결(spec.git) 읽기.

필드는 성격이 셋으로 나뉜다.
- 생성 요청 때 정해진 값: source·projectName·projectPath·repositoryUrl·credentialSecret·directory·pushEnabled
- provision이 나중에 채우는 값: projectId·ref (EXISTING은 생성 요청 때 이미 채워짐)
- provision 내부 처리용: groupPath·createIfMissing·createGroupIfMissing·tokenAccessLevel·tokenTtlDays
"""
from dataclasses import dataclass

from app.notebook.enums import ResourceSource


@dataclass(frozen=True)
class GitSpec:
    raw: dict   # spec.git

    @property
    def source(self) -> str | None:
        return self.raw.get("source")

    @property
    def is_new(self) -> bool:
        """WLM이 새로 만드는 저장소인지 (아니면 EXISTING: 목록에서 고른 저장소)"""
        return self.source == ResourceSource.NEW

    @property
    def project_name(self) -> str | None:
        """관리 그룹 아래 저장소 이름(경로). 없으면 Git을 연결하지 않은 Notebook"""
        return self.raw.get("projectName")

    @property
    def project_path(self) -> str | None:
        """관리 그룹을 포함한 저장소 경로 (예: default/notebook-test)"""
        return self.raw.get("projectPath")

    @property
    def repository_url(self) -> str | None:
        """clone에 쓰는 GitLab HTTPS 주소"""
        return self.raw.get("repositoryUrl")

    @property
    def credential_secret(self) -> str | None:
        """Git 인증 Secret 이름. 없으면 인증 없이 clone"""
        return self.raw.get("credentialSecret")

    @property
    def directory(self) -> str | None:
        """Workspace 볼륨 안의 clone 디렉터리"""
        return self.raw.get("directory")

    @property
    def push_enabled(self) -> bool:
        return bool(self.raw.get("pushEnabled"))

    @property
    def project_id(self) -> int | None:
        """GitLab 프로젝트 ID. NEW는 provision이 저장소를 만든 뒤 채운다"""
        return self.raw.get("projectId")

    @property
    def ref(self) -> str | None:
        """clone할 브랜치. 요청에 없으면 provision이 저장소 기본 브랜치로 채운다"""
        return self.raw.get("ref")

    @property
    def group_path(self) -> str | None:
        """(provision 내부 처리용) 저장소를 둘 관리 그룹"""
        return self.raw.get("groupPath")

    @property
    def create_if_missing(self) -> bool:
        """(provision 내부 처리용) 저장소가 없으면 만들지 (NEW)"""
        return bool(self.raw.get("createIfMissing"))

    @property
    def create_group_if_missing(self) -> bool:
        """(provision 내부 처리용) 관리 그룹이 없으면 만들지"""
        return bool(self.raw.get("createGroupIfMissing", False))

    @property
    def token_access_level(self) -> int | None:
        """(provision 내부 처리용) 생성 요청 시점의 토큰 권한"""
        return self.raw.get("tokenAccessLevel")

    @property
    def token_ttl_days(self) -> int | None:
        """(provision 내부 처리용) 생성 요청 시점의 토큰 유효기간"""
        return self.raw.get("tokenTtlDays")

    def with_project(self, project_id: int, ref: str) -> "GitSpec":
        """provision이 확정한 GitLab 프로젝트 ID·clone 브랜치를 채운 새 spec.git"""
        return GitSpec({**self.raw, "ref": ref, "projectId": project_id})
