from functools import wraps
from typing import Callable
from uuid import uuid4

from app.core.db.session import session, set_session_context, reset_session_context


def transactional[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    """세션 컨텍스트가 이미 있는 곳(HTTP 요청 등)에서 커밋/롤백 관리"""
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            result = func(*args, **kwargs)
            session.commit()
            return result
        except Exception as e:
            session.rollback()
            raise e

    return wrapper


def transactional_new[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    """
    HTTP 요청 외부(백그라운드/워커)에서 독립 세션을 만들고 transactional로 커밋
    (요청 세션의 롤백에 영향받지 않는 독립 커밋)
    """
    tx_func = transactional(func)

    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        context = set_session_context(session_id=str(uuid4()))
        try:
            return tx_func(*args, **kwargs)
        finally:
            session.remove()
            reset_session_context(context=context)

    return wrapper