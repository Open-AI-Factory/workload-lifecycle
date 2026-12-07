"""DB에 저장된 Notebook spec의 볼륨 항목(spec.volumes[]) 읽기."""
from dataclasses import dataclass

from app.notebook.enums import AccessMode, ResourceSource, VolumeKind


@dataclass(frozen=True)
class VolumeSpec:
    raw: dict   # spec.volumes의 항목 하나 (생성 요청의 Volume을 저장한 형태)

    @property
    def name(self) -> str:
        """PVC 이름"""
        return self.raw["name"]

    @property
    def kind(self) -> str | None:
        return self.raw.get("kind")

    @property
    def is_workspace(self) -> bool:
        return self.kind == VolumeKind.WORKSPACE

    @property
    def source(self) -> str:
        return self.raw["source"]

    @property
    def is_new(self) -> bool:
        """새 PVC를 만드는 볼륨인지 (아니면 EXISTING: 기존 PVC 재사용)"""
        return self.source == ResourceSource.NEW

    @property
    def mount_path(self) -> str:
        return self.raw["mountPath"]

    @property
    def access_mode(self) -> str:
        return self.raw["accessMode"]

    @property
    def is_read_only(self) -> bool:
        """Pod에 읽기 전용으로 마운트하는지 (ReadOnlyMany)"""
        return self.access_mode == AccessMode.READ_ONLY_MANY

    @property
    def size_gi(self) -> int:
        return self.raw["sizeGi"]

    @property
    def storage_class(self) -> str | None:
        """생략하면 None (클러스터 기본 StorageClass)"""
        return self.raw.get("storageClass")
