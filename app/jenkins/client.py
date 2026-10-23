import threading
from functools import wraps
from typing import Callable

import httpx

from app.core.config import config
from app.jenkins.client_exception import JenkinsApiException, JenkinsConnectException


def _wrap_jenkins_error[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return func(*args, **kwargs)
        except httpx.HTTPStatusError as e:
            # Jenkins는 실패 사유를 HTML 본문 대신 X-Error 헤더로 내려주는 경우가 많음
            reason = e.response.headers.get("X-Error") or e.response.reason_phrase
            raise JenkinsApiException(f"status_code: {e.response.status_code}, message: {reason}") from e
        except httpx.RequestError as e:
            raise JenkinsConnectException(str(e)) from e
        except Exception as e:
            raise JenkinsApiException(f"{type(e).__name__}: {e}") from e
    return wrapper


class JenkinsClient:
    _client: httpx.Client | None = None
    _lock = threading.Lock()

    @classmethod
    def get_client(cls) -> httpx.Client:
        if cls._client is None:
            with cls._lock:
                if cls._client is None:
                    cls._client = httpx.Client(
                        base_url=config.JENKINS_URL,
                        auth=(config.JENKINS_USER, config.JENKINS_TOKEN),
                        timeout=30,
                    )
        return cls._client


    @classmethod
    @_wrap_jenkins_error
    def create_item(cls, job_name: str, config_xml: str) -> None:
        cls.get_client().post(
            "/createItem",
            params={"name": job_name},
            content=config_xml,
            headers={"Content-Type": "application/xml"},
        ).raise_for_status()


    @classmethod
    @_wrap_jenkins_error
    def delete_item(cls, job_name: str) -> None:
        response = cls.get_client().post(f"/job/{job_name}/doDelete")
        # 성공 시 302 리다이렉트, 이미 없는 job은 404
        if response.status_code in (302, 404):
            return
        response.raise_for_status()
