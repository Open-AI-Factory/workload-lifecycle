from functools import wraps
from uuid import uuid4

from app.core.db.session import session, set_session_context, reset_session_context


def create_session(func):
    """
    HTTP 요청 외부에서 실행되는 백그라운드 작업에 사용합니다.
    ex. 노트북 생성, 파이프라인 실행
    """
    @wraps(func)
    async def _create_session(*args, **kwargs):
        session_id = str(uuid4())
        context = set_session_context(session_id=session_id)

        try:
            await func(*args, **kwargs)
        except Exception as e:
            await session.rollback()
            raise e
        finally:
            await session.remove()
            reset_session_context(context=context)

    return _create_session
