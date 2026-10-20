from app.core.config import config


def git_author():
    # 1차년도는 단일 계정 기준이므로 Git 커밋 작성자는 서버 설정값을 사용한다.
    return {"name": config.NOTEBOOK_GIT_AUTHOR_NAME, "email": config.NOTEBOOK_GIT_AUTHOR_EMAIL, "source": "CONFIG"}
