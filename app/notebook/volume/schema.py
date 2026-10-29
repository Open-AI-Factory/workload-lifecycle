"""볼륨(PVC) 요청·응답 스키마."""
import re

from pydantic import BaseModel, Field, model_validator

from app.notebook.base_schema import Input
from app.notebook.enums import AccessMode, ResourceSource, VolumeKind

# 컨테이너 안 절대 경로 (경로 조각은 영문·숫자·_ . -)
_MOUNT_PATH_PATTERN = re.compile(r"/(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+")


class Volume(Input):
    kind: VolumeKind = Field(description="WORKSPACE는 코드 작업공간, DATA는 데이터 볼륨입니다. 생성 시 WORKSPACE는 정확히 1개 필요합니다.")
    source: ResourceSource = Field(default=ResourceSource.NEW, validate_default=True, description="NEW는 새 PVC 생성, EXISTING은 GET /api/notebook-volumes에서 reusable=true인 기존 PVC 재사용입니다.")
    name: str = Field(pattern=r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$", description="PVC 이름. namespace 안에서 식별되며 EXISTING은 조회 결과의 이름을 사용합니다.", examples=["notebook-test-code"])
    sizeGi: int = Field(default=10, gt=0, description="새 PVC의 요청 용량(Gi). EXISTING은 이 값을 쓰지 않고 실제 PVC 용량으로 저장합니다(용량을 변경하지 않음).")
    storageClass: str | None = Field(default=None, description="허용된 StorageClass 이름. 생략하면 클러스터 기본값을 사용합니다. EXISTING은 이 값을 쓰지 않고 실제 PVC의 StorageClass로 저장합니다.", examples=["rook-ceph-block"])
    accessMode: AccessMode = Field(default=AccessMode.READ_WRITE_ONCE, validate_default=True, description="PVC 접근 모드. Workspace에는 ReadOnlyMany를 사용할 수 없습니다. EXISTING에서 ReadOnlyMany는 읽기 전용 마운트이고, 그 외에는 PVC의 실제 쓰기 모드로 저장합니다(쓰기 모드가 없는 PVC면 400 PVC_ACCESS_MODE_MISMATCH).")
    mountPath: str = Field(description="컨테이너 내부 절대 마운트 경로. 다른 볼륨 경로와 겹치면 안 됩니다.", examples=["/home/jovyan"])

    @model_validator(mode="after")
    def path(self):
        if not _MOUNT_PATH_PATTERN.fullmatch(self.mountPath):
            raise ValueError("Use an absolute mount path")
        if ".." in self.mountPath.split("/"):
            raise ValueError("Parent traversal is forbidden")
        return self


class NotebookVolumeSummary(BaseModel):
    name: str = Field(description="PVC 이름. namespace 안에서 식별되며 EXISTING은 조회 결과의 이름을 사용합니다.", examples=["notebook-test-code"])
    namespace: str = Field(description="PVC가 속한 namespace. 다른 namespace의 동명 PVC와 별개입니다.")
    kind: VolumeKind | None = Field(default=None, description="볼륨 종류. 관리 이력이 없는 PVC는 null입니다.")
    capacity: str | None = Field(default=None, description="실제 할당 용량. Kubernetes 수량 문자열(예: 10Gi).")
    requestedStorage: str | None = Field(default=None, description="PVC가 요청한 용량 문자열.")
    storageClass: str | None = Field(default=None, description="허용된 StorageClass 이름. 생략하면 클러스터 기본값을 사용합니다.", examples=["rook-ceph-block"])
    accessModes: list[str] = Field(description="PVC의 실제 접근 모드 목록.")
    state: str = Field(description="실제 PVC 상태: Pending/Bound/Lost/Terminating/Unknown.")
    assignedNotebookIds: list[str] = Field(description="조회한 워크스페이스에서 이 PVC를 할당한 Notebook ID 목록.")
    inUse: bool = Field(description="namespace의 Pod가 해당 PVC를 사용 중인지 여부.")
    reusable: bool = Field(description="기존 PVC 선택 가능 여부. 조회는 예약이 아니며 생성 시 다시 검증합니다.")
    reasonCode: str | None = Field(default=None, description="오류·불가 사유 코드. 정상 상태에서는 null.")
