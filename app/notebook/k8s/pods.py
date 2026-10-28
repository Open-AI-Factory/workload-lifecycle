"""Notebook Pod 목록 조회 결과.

쿠버네티스 Pod 객체의 상태 판단·변환(Ready 여부, 이름, 상세 API용 conditions)은 이 모듈에서만 하고,
reconcile은 의미(준비된 Pod가 있는지 등)만 다룬다. CR 하나를 감싸는 NotebookCR(k8s/cr.py)과 같은 방식이다.
"""
from dataclasses import dataclass
from datetime import datetime
from typing import cast

from kubernetes.client import V1Pod, V1PodCondition


@dataclass(frozen=True)
class NotebookPods:
    items: list[V1Pod]   # client가 조회한 Pod 목록 (종료 중인 Pod 포함)

    def __bool__(self) -> bool:
        """Pod가 하나라도 있으면 True (if pods: 로 쓸 수 있게)"""
        return bool(self.items)

    @property
    def names(self) -> list[str]:
        return [pod.metadata.name for pod in self.items]

    @property
    def any_ready(self) -> bool:
        """종료 중이 아니고 Ready=True인 Pod가 하나라도 있는지"""
        return any(_is_ready(pod) for pod in self.items)

    @property
    def conditions(self) -> list[dict]:
        """모든 Pod의 상태 조건 목록 (상세 API의 conditions로 노출)"""
        return [_condition_dict(condition) for pod in self.items for condition in pod.status.conditions or []]


def _is_ready(pod: V1Pod) -> bool:
    """종료 중이 아니고 Ready 조건이 True인 Pod"""
    if pod.metadata.deletion_timestamp:
        return False
    return any(c.type == "Ready" and c.status == "True" for c in pod.status.conditions or [])


def _condition_dict(condition: V1PodCondition) -> dict:
    # 쿠버네티스 클라이언트 docstring의 rtype이 'datetime'이라 IDE가 같은 이름의 모듈로 추론한다. 실제 값은 datetime 객체
    transition_time = cast(datetime | None, condition.last_transition_time)
    return {"type": condition.type, "status": str(condition.status).upper(),
            "reason": condition.reason, "message": condition.message,
            "lastTransitionTime": transition_time.isoformat() if transition_time else None}
