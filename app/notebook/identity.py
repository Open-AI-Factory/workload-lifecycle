import hashlib
import re
import requests
from fastapi import HTTPException
from app.core.config import config


def git_author(user):
    name, email = user.name, user.email
    source = "JWT"
    if (not name or not email) and config.NOTEBOOK_USERINFO_URL:
        if not user.bearer_token:
            raise HTTPException(503, "USER_PROFILE_UNAVAILABLE")
        try:
            response = requests.get(config.NOTEBOOK_USERINFO_URL,
                headers={"Authorization": "Bearer " + user.bearer_token},
                timeout=10, allow_redirects=False)
            response.raise_for_status()
            profile = response.json()
            name = profile.get("username") or profile.get("name")
            email = profile.get("email")
            source = "IAM"
        except (requests.RequestException, ValueError, AttributeError):
            raise HTTPException(503, "USER_PROFILE_UNAVAILABLE") from None
    if not name or not email:
        if config.NOTEBOOK_USERINFO_URL:
            raise HTTPException(503, "USER_PROFILE_INCOMPLETE")
        name = name or user.owner
        email = email or hashlib.sha256(user.owner.encode()).hexdigest()[:20] + "@users.wlm.invalid"
        source = "SUBJECT_FALLBACK"
    if not isinstance(name, str) or not name.strip() or len(name) > 255 or any(c in name for c in "\r\n\x00"):
        raise HTTPException(400, "GIT_AUTHOR_INVALID")
    if not isinstance(email, str) or not re.fullmatch(r"[^\s<>@]+@[^\s<>@]+", email):
        raise HTTPException(400, "GIT_AUTHOR_INVALID")
    return {"name": name.strip(), "email": email, "source": source}
