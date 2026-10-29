"""PVC 조회 결과.

쿠버네티스 PVC 객체에서 소유 Notebook(라벨)·삭제 중 여부·상태·용량을 읽는 일은 이 클래스에서만 한다.
NotebookCR(k8s/cr.py)·NotebookPods(k8s/pods.py)와 같은 방식이다.
"""
import math
from dataclasses import dataclass

from kubernetes.client import V1PersistentVolumeClaim
from kubernetes.utils import parse_quantity

from app.notebook.enums import AccessMode
from app.notebook.k8s.labels import NOTEBOOK_LABEL
from app.notebook.volume.spec import VolumeSpec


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

    @property
    def state(self) -> str:
        """목록 응답용 상태. 삭제 중이면 Terminating, 아니면 phase(Pending·Bound·Lost), 모르면 Unknown"""
        if self.is_terminating:
            return "Terminating"
        return self.raw.status.phase or "Unknown"

    @property
    def is_bound(self) -> bool:
        return self.state == "Bound"

    @property
    def capacity(self) -> str | None:
        """실제 할당된 용량 (예: 10Gi)"""
        return (self.raw.status.capacity or {}).get("storage")

    @property
    def requested_storage(self) -> str | None:
        """생성 시 요청한 용량"""
        return (self.raw.spec.resources.requests or {}).get("storage")

    @property
    def size_gi(self) -> int | None:
        """실제 용량(아직 없으면 요청 용량)을 Gi 단위로 올림. 둘 다 없으면 None"""
        quantity = self.capacity or self.requested_storage
        if quantity is None:
            return None
        return math.ceil(parse_quantity(quantity) / 2 ** 30)

    @property
    def storage_class(self) -> str | None:
        return self.raw.spec.storage_class_name

    @property
    def access_modes(self) -> list[str]:
        return self.raw.spec.access_modes or []

    @property
    def writable_access_mode(self) -> str | None:
        """쓰기 가능한 접근 모드(ReadWriteOnce·ReadWriteMany) 중 PVC에 먼저 적힌 것. 읽기 전용만 있으면 None"""
        writable = (AccessMode.READ_WRITE_ONCE, AccessMode.READ_WRITE_MANY)
        return next((mode for mode in self.access_modes if mode in writable), None)


def pvc_manifest(volume: VolumeSpec, notebook_id: str) -> dict:
    """NEW 볼륨 요청으로 만드는 PVC 본문. NOTEBOOK_LABEL(소유 Notebook ID)을 붙여 WLM이 만든 PVC로 구분한다"""
    body = {"apiVersion": "v1", "kind": "PersistentVolumeClaim",
            "metadata": {"name": volume.name, "labels": {NOTEBOOK_LABEL: notebook_id}},
            "spec": {"accessModes": [volume.access_mode],
                     "resources": {"requests": {"storage": f"{volume.size_gi}Gi"}}}}
    if volume.storage_class:
        body["spec"]["storageClassName"] = volume.storage_class
    return body
