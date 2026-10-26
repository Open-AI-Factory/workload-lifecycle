import threading
from functools import wraps
from typing import Any, Callable
from urllib.parse import urlparse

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
    def create_item(cls, item_name: str, config_xml: str) -> None:
        cls.get_client().post(
            "/createItem",
            params={"name": item_name},
            content=config_xml,
            headers={"Content-Type": "application/xml"},
        ).raise_for_status()


    @classmethod
    @_wrap_jenkins_error
    def delete_item(cls, item_name: str) -> None:
        response = cls.get_client().post(f"/job/{item_name}/doDelete")
        # 성공 시 302 리다이렉트, 이미 없는 job은 404
        if response.status_code in (302, 404):
            return
        response.raise_for_status()


    @classmethod
    @_wrap_jenkins_error
    def build_item(cls, item_name: str, params: dict[str, str]) -> int:
        """빌드 요청 후 queue id 반환"""
        response = cls.get_client().post(f"/job/{item_name}/buildWithParameters", data=params)
        response.raise_for_status()
        # Location: {요청 URL}/queue/item/{id}/ - host는 Jenkins 설정 URL이라 경로에서 id만 사용
        return int(urlparse(response.headers["Location"]).path.rstrip("/").rsplit("/", 1)[-1])


    @classmethod
    @_wrap_jenkins_error
    def get_queue_item(cls, queue_id: int) -> dict[str, Any] | None:
        """queue 항목 조회 (큐를 떠난 항목은 5분간 보관, 이후 404 -> None)"""
        response = cls.get_client().get(f"/queue/item/{queue_id}/api/json")
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()


    @classmethod
    @_wrap_jenkins_error
    def get_build(cls, item_name: str, build_number: int) -> dict[str, Any]:
        """
        빌드 조회 
        building: bool,
        result: SUCCESS | UNSTABLE | FAILURE | NOT_BUILT | ABORTED,
        timestamp(ms), duration(ms))
        """
        response = cls.get_client().get(
            f"/job/{item_name}/{build_number}/api/json",
            params={"tree": "number,building,result,timestamp,duration"},
        )
        response.raise_for_status()
        return response.json()
