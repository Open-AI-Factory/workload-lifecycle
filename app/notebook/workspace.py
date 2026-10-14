"""Workspace boundary; replace configuration mapping with IAM/DB lookup in year 2."""
from dataclasses import dataclass
import re
from fastapi import HTTPException
from app.core.config import config


@dataclass(frozen=True)
class WorkspaceContext:
    workspace_id: str
    namespace: str


class WorkspaceResolver:
    def authorize(self, workspace_id, user):
        if not config.NOTEBOOK_WORKSPACE_ENABLED:
            if workspace_id != config.NOTEBOOK_DEFAULT_WORKSPACE_ID:
                raise HTTPException(400, "WORKSPACE_FEATURE_DISABLED")
            return
        if workspace_id != config.NOTEBOOK_DEFAULT_WORKSPACE_ID and workspace_id not in user.workspace_ids:
            raise HTTPException(403, "WORKSPACE_ACCESS_DENIED")

    def resolve(self, workspace_id, user):
        workspace_id = workspace_id or config.NOTEBOOK_DEFAULT_WORKSPACE_ID
        self.authorize(workspace_id, user)
        namespace = config.NOTEBOOK_WORKSPACE_NAMESPACES.get(workspace_id)
        if namespace is None and workspace_id == config.NOTEBOOK_DEFAULT_WORKSPACE_ID:
            namespace = config.NOTEBOOK_NAMESPACE
        if not namespace:
            raise HTTPException(503, "WORKSPACE_NAMESPACE_NOT_CONFIGURED" if config.NOTEBOOK_WORKSPACE_ENABLED else "NOTEBOOK_NAMESPACE_NOT_CONFIGURED")
        if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", namespace):
            raise HTTPException(503, "WORKSPACE_NAMESPACE_INVALID")
        return WorkspaceContext(workspace_id, namespace)


workspace_resolver = WorkspaceResolver()
