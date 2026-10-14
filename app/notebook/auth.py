from dataclasses import dataclass, field
import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from app.core.config import config

bearer = HTTPBearer()


@dataclass
class Principal:
    owner: str
    permissions: set[str]
    workspace_ids: frozenset[str] = frozenset()
    tenant_id: str | None = None
    name: str | None = None
    email: str | None = None
    bearer_token: str | None = field(default=None, repr=False)

    def require(self, permission):
        if permission not in self.permissions:
            raise HTTPException(403, "PERMISSION_DENIED")


def principal(auth: HTTPAuthorizationCredentials = Depends(bearer)):
    try:
        claims = jwt.decode(auth.credentials, config.JWT_SECRET_KEY,
                            algorithms=[config.JWT_ALGORITHM], options={"require": ["exp"]})
        owner = claims.get("sub") or claims.get("user_id")
        permissions = claims.get("permissions", [])
        workspace_ids = claims.get("workspaceIds", [])
        # Extension contract: signed tenantId only; never trust request headers/body.
        tenant_id = claims.get("tenantId")
        if tenant_id is not None and (not isinstance(tenant_id, str) or not tenant_id.strip()):
            raise ValueError("Invalid tenant identity")
        if not isinstance(workspace_ids, list) or not all(isinstance(w, str) and w for w in workspace_ids):
            raise ValueError("Invalid workspace membership")
        if owner is None or not isinstance(permissions, list) or not all(isinstance(p, str) for p in permissions):
            raise ValueError("Invalid principal")
        name = claims.get("name") or claims.get("preferred_username")
        email = claims.get("email")
        if any(value is not None and (not isinstance(value, str) or any(ord(c) < 32 for c in value)) for value in (name, email)):
            raise ValueError("Invalid user profile")
        return Principal(str(owner), set(permissions), frozenset(workspace_ids), tenant_id, name, email, auth.credentials)
    except (jwt.PyJWTError, ValueError):
        raise HTTPException(401, "INVALID_TOKEN") from None
