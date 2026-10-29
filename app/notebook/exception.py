"""notebook 패키지 공용 예외와 예외 변환."""
from functools import wraps
from typing import Callable

from fastapi import HTTPException


class NotebookOperationError(Exception):
    """reconcile 중 규칙 위반으로 작업을 멈출 때 쓰는 오류. code는 그대로 Notebook의 reasonCode가 된다.
    (Kubernetes 호출 실패는 NotebookApiException, GitLab 실패는 GitLabError)"""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def unavailable_as_503[**P, R](code: str, errors: tuple[type[Exception], ...] = (Exception,)) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """외부 시스템(Kubernetes·GitLab) 호출이 errors로 실패하면 503 code로 바꾼다 (API 요청 처리용).
    원인(응답 본문 등)은 응답에 노출하지 않는다. 함수가 직접 던진 HTTPException은 그대로 올린다"""
    def decorator(func: Callable[P, R]) -> Callable[P, R]:
        @wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            try:
                return func(*args, **kwargs)
            except HTTPException:
                raise
            except errors:
                raise HTTPException(503, code) from None
        return wrapper
    return decorator
