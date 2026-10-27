"""Notebook별 Git 인증 Secret 조회 결과.

provision이 GitLab 프로젝트 액세스 토큰을 발급해 이 Secret에 담고, Notebook Pod는 askpass 스크립트로 읽어 쓴다.
쿠버네티스 Secret 객체에서 소유 Notebook·GitLab 프로젝트(라벨), 토큰 ID·만료일(annotation),
들어 있는 키(data)를 읽는 일은 이 클래스에서만 한다. NotebookPvc(pvc.py)와 같은 방식이다.
"""
from dataclasses import dataclass
from datetime import date, datetime, timezone

from kubernetes.client import V1Secret

from app.notebook.labels import NOTEBOOK_LABEL

# 라벨: 토큰을 발급한 GitLab 프로젝트 ID
GITLAB_PROJECT_LABEL = "gitlab-project"
# annotation: 폐기(revoke)할 때 쓰는 토큰 ID와 만료일(YYYY-MM-DD)
TOKEN_ID_ANNOTATION = "gitlab-token-id"
TOKEN_EXPIRES_AT_ANNOTATION = "gitlab-token-expires-at"
# data 키: Pod에 같은 이름의 파일로 마운트된다 (/git-auth/askpass, /git-auth/token)
ASKPASS_KEY = "askpass"
TOKEN_KEY = "token"


@dataclass(frozen=True)
class GitCredentialSecret:
    raw: V1Secret   # client가 조회한 Secret 원본

    @property
    def labels(self) -> dict:
        return self.raw.metadata.labels or {}

    @property
    def annotations(self) -> dict:
        return self.raw.metadata.annotations or {}

    @property
    def data(self) -> dict:
        return self.raw.data or {}

    @property
    def owner(self) -> str | None:
        """이 Secret을 만든 Notebook ID (NOTEBOOK_LABEL 값)"""
        return self.labels.get(NOTEBOOK_LABEL)

    def is_owned_by(self, notebook_id: str) -> bool:
        return self.owner == notebook_id

    @property
    def project_id(self) -> int | None:
        """토큰을 발급한 GitLab 프로젝트 ID. 없거나 숫자가 아니면 None"""
        return _positive_int(self.labels.get(GITLAB_PROJECT_LABEL))

    def is_for_project(self, project_id: int) -> bool:
        return self.project_id == project_id

    @property
    def has_askpass(self) -> bool:
        return bool(self.data.get(ASKPASS_KEY))

    @property
    def has_token(self) -> bool:
        return bool(self.data.get(TOKEN_KEY))

    @property
    def token_id(self) -> int | None:
        """GitLab 토큰 ID. 없거나 양의 정수가 아니면 None"""
        return _positive_int(self.annotations.get(TOKEN_ID_ANNOTATION))

    @property
    def is_revocable(self) -> bool:
        """토큰 폐기(revoke)에 필요한 프로젝트 ID와 토큰 ID가 모두 있는지"""
        return self.project_id is not None and self.token_id is not None

    @property
    def expires_at(self) -> date | None:
        """토큰 만료일. 없거나 날짜 형식이 아니면 None"""
        try:
            return date.fromisoformat(self.annotations.get(TOKEN_EXPIRES_AT_ANNOTATION, ""))
        except ValueError:
            return None

    @property
    def is_expired(self) -> bool:
        """만료일이 오늘(UTC) 이전이거나 오늘인지. 만료일을 알 수 없으면 False (expires_at으로 따로 확인)"""
        if self.expires_at is None:
            return False
        return self.expires_at <= datetime.now(timezone.utc).date()


def _positive_int(value: str | None) -> int | None:
    """라벨·annotation 문자열을 양의 정수로. 아니면 None"""
    if not value:
        return None
    if not value.isdigit():
        return None
    number = int(value)
    if number == 0:
        return None
    return number
