"""Notebook별 GitLab 프로젝트 액세스 토큰 정책 (권한·유효기간)."""
from app.core.config import config
from app.notebook.gitlab.validator import validate_token_policy


def token_policy(access_level: int | None = None, ttl_days: int | None = None) -> tuple[int, int]:
    """(권한, 유효기간 일수). 인자가 없으면 서버 설정(GITLAB_NOTEBOOK_TOKEN_*)을 쓴다.
    생성 요청 때 정한 값을 spec.git에 저장하고 provision은 그 값을 넘긴다 (설정이 나중에 바뀌어도 같은 정책)"""
    level = config.GITLAB_NOTEBOOK_TOKEN_ACCESS_LEVEL if access_level is None else access_level
    days = config.GITLAB_NOTEBOOK_TOKEN_TTL_DAYS if ttl_days is None else ttl_days
    validate_token_policy(level, days)
    return level, days
