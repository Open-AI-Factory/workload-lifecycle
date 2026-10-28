"""PVC 조회 결과.

쿠버네티스 PVC 객체에서 소유 Notebook(라벨)·삭제 중 여부를 읽는 일은 이 클래스에서만 한다.
NotebookCR(cr.py)·NotebookPods(pods.py)와 같은 방식이다.
"""
from dataclasses import dataclass

from kubernetes.client import V1PersistentVolumeClaim

from app.notebook.labels import NOTEBOOK_LABEL


@dataclass(frozen=True)
class NotebookPvc:
    raw: V1PersistentVolumeClaim   # client가 조회한 PVC 원본

    @property
    def name(self) -> str:
        return self.raw.metadata.name

    @property
    def owner(self) -> str | None:
        """이 PVC를 만든 Notebook ID (NOTEBOOK_LABEL 값). WLM이 만들지 않았으면 None"""
        return (self.raw.metadata.labels or {}).get(NOTEBOOK_LABEL)

    @property
    def is_created_by_wlm(self) -> bool:
        """WLM이 만든 PVC인지 (NOTEBOOK_LABEL이 있는지)"""
        return bool(self.owner)

    @property
    def is_terminating(self) -> bool:
        """삭제 요청을 받아 사라지는 중인지 (deletionTimestamp)"""
        return bool(self.raw.metadata.deletion_timestamp)

    def is_owned_by(self, notebook_id: str) -> bool:
        return self.owner == notebook_id
