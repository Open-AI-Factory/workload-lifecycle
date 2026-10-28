"""Kubeflow Notebook CR(Custom Resource) 조회 결과.

쿠버네티스 클라이언트는 CR을 구조를 모르는 dict로 돌려준다.
dict 경로(metadata.annotations 등) 해석은 이 클래스에서만 하고, reconcile은 의미(중지됨·삭제 중)만 다룬다.
"""
from dataclasses import dataclass

# notebook-controller가 이 annotation이 있으면 StatefulSet replicas를 0으로 줄인다 (Pod 종료, CR·PVC는 유지)
STOP = "kubeflow-resource-stopped"


@dataclass(frozen=True)
class NotebookCR:
    raw: dict   # API가 돌려준 CR 원본

    @property
    def metadata(self) -> dict:
        return self.raw.get("metadata") or {}

    @property
    def annotations(self) -> dict:
        return self.metadata.get("annotations") or {}

    @property
    def is_stopped(self) -> bool:
        """중지 annotation이 붙어 있는지"""
        return STOP in self.annotations

    @property
    def is_deleting(self) -> bool:
        """CR 삭제가 이미 진행 중인지 (deletionTimestamp)"""
        return bool(self.metadata.get("deletionTimestamp"))
