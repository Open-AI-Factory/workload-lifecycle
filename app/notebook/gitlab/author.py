"""Notebook에서 Git 커밋할 때 쓰는 작성자. clone할 때 저장소의 user.name·user.email로 설정된다."""
from app.core.config import config


def git_author() -> dict:
    """1차년도는 단일 계정이라 서버 설정값을 쓴다 (source=CONFIG)"""
    return {"name": config.NOTEBOOK_GIT_AUTHOR_NAME, "email": config.NOTEBOOK_GIT_AUTHOR_EMAIL, "source": "CONFIG"}
