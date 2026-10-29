"""Workspace 경계: 워크스페이스 ID → Notebook을 둘 namespace (모든 하위 도메인이 쓰는 공용 컨텍스트).

1차년도는 설정값으로 매핑하고, 2차년도에 IAM/DB 조회로 바꾼다.
"""
import re
from dataclasses import dataclass

from fastapi import HTTPException

from app.core.config import config

# Kubernetes namespace 이름 규칙 (RFC 1123 label)
_NAMESPACE_PATTERN = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


@dataclass(frozen=True)
class WorkspaceContext:
    workspace_id: str
    namespace: str


class WorkspaceResolver:
    def resolve(self, workspace_id: str | None) -> WorkspaceContext:
        """요청의 workspaceId(생략하면 기본 워크스페이스)를 namespace로 바꾼다"""
        workspace_id = workspace_id or config.NOTEBOOK_DEFAULT_WORKSPACE_ID
        self.authorize(workspace_id)
        namespace = _namespace_of(workspace_id)
        _validate_namespace(namespace)
        return WorkspaceContext(workspace_id, namespace)

    def authorize(self, workspace_id: str) -> None:
        """워크스페이스 기능이 꺼져 있으면(1차년도) 기본 워크스페이스만 쓸 수 있다"""
        if config.NOTEBOOK_WORKSPACE_ENABLED:
            return
        if workspace_id != config.NOTEBOOK_DEFAULT_WORKSPACE_ID:
            raise HTTPException(400, "WORKSPACE_FEATURE_DISABLED")


def _namespace_of(workspace_id: str) -> str | None:
    """NOTEBOOK_WORKSPACE_NAMESPACES 매핑. 매핑이 없는 기본 워크스페이스는 NOTEBOOK_NAMESPACE"""
    namespace = config.NOTEBOOK_WORKSPACE_NAMESPACES.get(workspace_id)
    if namespace is not None:
        return namespace
    if workspace_id == config.NOTEBOOK_DEFAULT_WORKSPACE_ID:
        return config.NOTEBOOK_NAMESPACE
    return None


def _validate_namespace(namespace: str | None) -> None:
    if not namespace:
        raise HTTPException(503, _missing_namespace_code())
    if not _NAMESPACE_PATTERN.fullmatch(namespace):
        raise HTTPException(503, "WORKSPACE_NAMESPACE_INVALID")


def _missing_namespace_code() -> str:
    if config.NOTEBOOK_WORKSPACE_ENABLED:
        return "WORKSPACE_NAMESPACE_NOT_CONFIGURED"
    return "NOTEBOOK_NAMESPACE_NOT_CONFIGURED"


workspace_resolver = WorkspaceResolver()
