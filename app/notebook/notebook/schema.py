"""Notebook 요청·응답 스키마 (볼륨은 volume/schema, Git은 gitlab/schema)."""
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.notebook.base_schema import Input
from app.notebook.enums import Ide, NotebookOperation, NotebookState, NotebookStatus, VolumeKind, VolumePolicy
from app.notebook.gitlab.schema import Git, GitDetail
from app.notebook.k8s.manifest import RESERVED_MOUNT_DIRS, RESERVED_VOLUME_NAMES, SHARED_MEMORY_DIR
from app.notebook.volume.schema import Volume


class Resources(Input):
    cpu: float = Field(default=1, gt=0, description="CPU 요청량(코어). 0보다 커야 합니다.")
    cpuLimit: float | None = Field(default=None, gt=0, description="CPU 상한(코어). 요청량 이상이어야 하며 생략하면 요청량을 사용합니다.")
    memoryGi: float = Field(default=2, gt=0, description="메모리 요청량(Gi).")
    memoryLimitGi: float | None = Field(default=None, gt=0, description="메모리 상한(Gi). 요청량 이상이어야 하며 생략하면 요청량을 사용합니다.")
    gpu: int = Field(default=0, ge=0, strict=True, description="GPU 요청 개수. GPU 없는 환경에서는 0.")
    sharedMemory: bool = Field(default=False, description="/dev/shm을 메모리 기반 볼륨으로 확장할지 여부.")

    @model_validator(mode="after")
    def limits(self):
        if self.cpuLimit is not None and self.cpuLimit < self.cpu:
            raise ValueError("CPU limit must be >= request")
        if self.memoryLimitGi is not None and self.memoryLimitGi < self.memoryGi:
            raise ValueError("Memory limit must be >= request")
        return self


class Create(Input):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, json_schema_extra={"examples": [{
        "displayName": "notebook-test", "ide": "jupyter",
        "image": "ghcr.io/kubeflow/kubeflow/notebook-servers/jupyter-scipy:v1.11.0",
        "resources": {"cpu": 1, "memoryGi": 2, "gpu": 0, "sharedMemory": False},
        "volumes": [{"kind": "WORKSPACE", "source": "NEW", "name": "notebook-test-code",
                     "sizeGi": 10, "storageClass": "rook-ceph-block",
                     "accessMode": "ReadWriteOnce", "mountPath": "/home/jovyan"}],
        "git": {"source": "NEW", "projectName": "notebook-test"}
    }]})
    workspaceId: str | None = Field(default=None, min_length=1, max_length=128, description="2차년도 확장용. 1차년도에는 생략하세요.")
    displayName: str = Field(min_length=1, max_length=255, description="화면에 표시할 Notebook 이름. notebookId와 다릅니다.", examples=["notebook-test"])
    description: str | None = Field(default=None, description="Notebook 설명.")
    ide: Ide = Field(default=Ide.JUPYTER, validate_default=True, description="개발환경 종류: jupyter, vscode, rstudio.")
    image: str = Field(description="GET /api/notebook-images에서 조회한 해당 IDE 이미지 주소.", examples=["ghcr.io/kubeflow/kubeflow/notebook-servers/jupyter-scipy:v1.11.0"])
    resources: Resources = Field(default_factory=Resources, description="CPU·메모리·GPU 요청과 제한.")
    volumes: list[Volume] = Field(description="연결할 PVC 목록. Workspace 1개와 선택적 Data 볼륨들.")
    git: Git = Field(description="연결할 GitLab 저장소(필수). 저장소 1개에는 삭제되지 않은 Notebook 1개만 연결할 수 있습니다. 토큰 값은 요청하지 않습니다.")

    @model_validator(mode="after")
    def mounts(self):
        _validate_single_workspace(self.volumes)
        _validate_unique_names(self.volumes)
        _validate_not_reserved(self.volumes)
        _validate_mounts_not_overlap([volume.mountPath for volume in self.volumes])
        return self


class Preview(Create):
    git: Any = Field(default=None, description="Preview에서는 검증하거나 manifest에 반영하지 않습니다. Git 검증은 생성 API에서 수행합니다.")


class Delete(Input):
    volumePolicies: dict[str, VolumePolicy] = Field(default_factory=dict, description="삭제 요청 전용 정책. PVC 이름별 RETAIN(보존)/DELETE(삭제). 미지정 PVC는 보존합니다. 조회된 상태나 생성 정책이 아닙니다.", examples=[{"notebook-test-code":"RETAIN"}])


class Launch(Input):
    ide: Ide = Field(description="개발환경 종류: jupyter, vscode, rstudio.")


class NotebookAccess(BaseModel):
    ready: bool = Field(description="실행·Service 엔드포인트·라우팅이 준비되었는지 여부.")
    url: str | None = Field(default=None, description="로그인 세션이 있는 브라우저용 Notebook 직접 URL. jupyter는 git clone 디렉터리(예: /lab/tree/project)에서 열립니다. 준비되지 않으면 null.")
    loginUrl: str | None = Field(default=None, description="화면 연결 버튼에서 열 URL. Kubeflow 로그인 후 Notebook으로 이동합니다.")
    authenticationRequired: bool = Field(default=True, description="Gateway 로그인과 Profile 접근권한이 필요합니다.")
    reasonCode: str | None = Field(default=None, description="오류·불가 사유 코드. 정상 상태에서는 null.")


class NotebookDetail(BaseModel):
    notebookId: str = Field(description="실제 Notebook 식별자. 상세·시작·중지·삭제·접속 URL 경로에 사용합니다.")
    displayName: str = Field(description="화면에 표시할 Notebook 이름. notebookId와 다릅니다.", examples=["notebook-test"])
    workspaceId: str = Field(description="2차년도 확장용. 1차년도에는 생략하세요.")
    k8sNamespace: str = Field(description="실제 Notebook/PVC가 배포된 Kubernetes namespace.")
    description: str | None = Field(default=None, description="Notebook 설명.")
    ide: Ide = Field(description="개발환경 종류: jupyter, vscode, rstudio.")
    image: str = Field(description="GET /api/notebook-images에서 조회한 해당 IDE 이미지 주소.", examples=["ghcr.io/kubeflow/kubeflow/notebook-servers/jupyter-scipy:v1.11.0"])
    createdAt: datetime = Field(description="등록 시각(UTC).")
    status: NotebookStatus = Field(description="화면 표시용 상태. 진행 중이거나 실패한 작업(operationStatus)이 있으면 그 작업, 없으면 관찰된 state입니다. 강제 삭제도 DELETING이며, PENDING은 실행 중이던 Pod가 아직 준비되지 않은 상태입니다.")
    state: NotebookState = Field(description="현재 관찰된 Notebook 상태.")
    operationStatus: NotebookOperation = Field(description="비동기 처리 상태. NONE은 진행 중인 작업 없음, DELETE_FAILED는 삭제 실패입니다.")
    resources: Resources = Field(description="CPU·메모리·GPU 요청과 제한.")
    volumes: list[Volume] = Field(description="연결할 PVC 목록. Workspace 1개와 선택적 Data 볼륨들.")
    conditions: list[dict] = Field(description="Pod 상태 조건 목록.")
    reasonCode: str | None = Field(default=None, description="오류·불가 사유 코드. 정상 상태에서는 null.")
    gitUrl: str | None = Field(default=None, description="Git 원격 저장소 URL.")
    gitRef: str | None = Field(default=None, description="Git checkout ref.")
    git: GitDetail = Field(description="Git 연결 상태. 인증 토큰과 Secret 내용은 반환하지 않습니다.")
    installLog: list[dict] = Field(description="설치 로그. 현재 구현은 빈 배열을 반환합니다.")
    access: NotebookAccess | None = Field(default=None, description="연결 준비 상태와 직접/로그인 URL. ready는 로그인 완료를 뜻하지 않습니다.")
    gitAuthor: dict[str, str] | None = Field(default=None, description="Git 커밋 작성자 name/email/source. 1차년도에는 서버 설정값(source=CONFIG)을 사용합니다.")


class NotebookError(BaseModel):
    detail: str = Field(description="오류 사유 코드.")


def _validate_single_workspace(volumes: list[Volume]) -> None:
    if sum(volume.kind == VolumeKind.WORKSPACE for volume in volumes) != 1:
        raise ValueError("Exactly one WORKSPACE volume is required")


def _validate_unique_names(volumes: list[Volume]) -> None:
    if len({volume.name for volume in volumes}) != len(volumes):
        raise ValueError("Duplicate PVC names")


def _validate_not_reserved(volumes: list[Volume]) -> None:
    """WLM이 Pod에 직접 붙이는 볼륨(공유 메모리·Git 인증 등)의 이름·경로는 쓸 수 없다"""
    if any(volume.name in RESERVED_VOLUME_NAMES for volume in volumes):
        raise ValueError("Reserved volume name")
    if any(_is_reserved_mount_path(volume.mountPath) for volume in volumes):
        raise ValueError("Reserved mount path")


def _is_reserved_mount_path(path: str) -> bool:
    """/dev/shm 자체, Git 인증·CA 디렉터리와 그 아래"""
    if path == SHARED_MEMORY_DIR:
        return True
    return any(path == directory or path.startswith(directory + "/") for directory in RESERVED_MOUNT_DIRS)


def _validate_mounts_not_overlap(paths: list[str]) -> None:
    """같은 경로이거나 한 경로가 다른 경로 아래에 있으면 안 된다"""
    for index, path in enumerate(paths):
        for other in paths[index + 1:]:
            if path == other or path.startswith(other + "/") or other.startswith(path + "/"):
                raise ValueError("Volume mounts must not overlap")
