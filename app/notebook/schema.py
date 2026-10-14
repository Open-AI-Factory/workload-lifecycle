import re
from datetime import datetime
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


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


class Volume(Input):
    kind: Literal["WORKSPACE", "DATA"] = Field(description="WORKSPACE는 코드 작업공간, DATA는 데이터 볼륨입니다. 생성 시 WORKSPACE는 정확히 1개 필요합니다.")
    source: Literal["NEW", "EXISTING"] = Field(default="NEW", description="NEW는 새 PVC 생성, EXISTING은 같은 namespace의 본인 소유 미사용 PVC 재사용입니다.")
    name: str = Field(pattern=r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$", description="PVC 이름. namespace 안에서 식별되며 EXISTING은 조회 결과의 이름을 사용합니다.", examples=["notebook-test-code"])
    sizeGi: int = Field(default=10, gt=0, description="새 PVC의 요청 용량(Gi). EXISTING의 용량을 변경하지 않습니다.")
    storageClass: str | None = Field(default=None, description="허용된 StorageClass 이름. 생략하면 클러스터 기본값을 사용합니다.", examples=["rook-ceph-block"])
    accessMode: Literal["ReadWriteOnce", "ReadOnlyMany", "ReadWriteMany"] = Field(default="ReadWriteOnce", description="PVC 접근 모드. Workspace에는 ReadOnlyMany를 사용할 수 없습니다.")
    mountPath: str = Field(description="컨테이너 내부 절대 마운트 경로. 다른 볼륨 경로와 겹치면 안 됩니다.", examples=["/home/jovyan"])

    @model_validator(mode="after")
    def path(self):
        if not re.fullmatch(r"/(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+", self.mountPath):
            raise ValueError("Use an absolute mount path")
        if ".." in self.mountPath.split("/"):
            raise ValueError("Parent traversal is forbidden")
        return self


class Git(Input):
    repositoryUrl: str | None = Field(default=None, description="기존 저장소 HTTPS URL. projectName과 동시에 지정하지 않습니다. URL에 인증정보를 넣지 마세요.")
    projectName: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9-]{0,40}$", description="관리형 GitLab 프로젝트 경로 이름. 1차년도에는 default/{projectName}으로 조회·생성합니다. 같은 이름의 저장소는 재사용합니다.", examples=["notebook-test"])
    createIfMissing: bool = Field(default=False, description="관리형 프로젝트가 없으면 생성합니다. notebook:git-create 권한이 필요합니다.")
    ref: str = Field(default="main", pattern=r"^[A-Za-z0-9][A-Za-z0-9_./-]*$", description="checkout할 branch/tag/commit. 실제 존재 여부는 생성 처리에서 확인합니다.")
    directory: str = Field(default="project", pattern=r"^[A-Za-z0-9_-]+$", description="Workspace 볼륨 안의 clone 디렉터리 이름.")
    credentialSecret: str | None = Field(default=None, pattern=r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$", description="외부 저장소 인증용 기존 Secret 이름. 관리형 projectName 사용 시 생략합니다.")

    @model_validator(mode="after")
    def url(self):
        if bool(self.repositoryUrl) == bool(self.projectName):
            raise ValueError("Specify exactly one repositoryUrl or managed projectName")
        if self.projectName:
            if self.credentialSecret:
                raise ValueError("Managed projects provision credentials automatically")
            return self
        if self.createIfMissing:
            raise ValueError("createIfMissing requires a managed projectName")
        url = urlsplit(self.repositoryUrl)
        if url.scheme != "https" or not url.hostname or url.username or url.password or url.query or url.fragment:
            raise ValueError("Git requires an HTTPS URL without embedded credentials")
        return self


class Create(Input):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, json_schema_extra={"examples": [{
        "displayName": "notebook-test", "ide": "jupyter",
        "image": "ghcr.io/kubeflow/kubeflow/notebook-servers/jupyter-scipy:v1.11.0",
        "resources": {"cpu": 1, "memoryGi": 2, "gpu": 0, "sharedMemory": False},
        "volumes": [{"kind": "WORKSPACE", "source": "NEW", "name": "notebook-test-code",
                     "sizeGi": 10, "storageClass": "rook-ceph-block",
                     "accessMode": "ReadWriteOnce", "mountPath": "/home/jovyan"}],
        "git": {"projectName": "notebook-test", "createIfMissing": True, "ref": "main", "directory": "project"}
    }]})
    workspaceId: str | None = Field(default=None, min_length=1, max_length=128, description="2차년도 확장용. 1차년도에는 생략하세요.")
    displayName: str = Field(min_length=1, max_length=255, description="화면에 표시할 Notebook 이름. notebookId와 다릅니다.", examples=["notebook-test"])
    description: str | None = Field(default=None, description="Notebook 설명.")
    ide: Literal["jupyter", "vscode", "rstudio"] = Field(default="jupyter", description="개발환경 종류: jupyter, vscode, rstudio.")
    image: str = Field(description="GET /api/notebook-images에서 조회한 해당 IDE 이미지 주소.", examples=["ghcr.io/kubeflow/kubeflow/notebook-servers/jupyter-scipy:v1.11.0"])
    resources: Resources = Field(default_factory=Resources, description="CPU·메모리·GPU 요청과 제한.")
    volumes: list[Volume] = Field(description="연결할 PVC 목록. Workspace 1개와 선택적 Data 볼륨들.")
    git: Git | None = Field(default=None, description="선택적 Git 연결. 생략 시 서버 자동 연결 설정에 따릅니다. 토큰 값은 요청하지 않습니다.")

    @model_validator(mode="after")
    def mounts(self):
        if sum(v.kind == "WORKSPACE" for v in self.volumes) != 1:
            raise ValueError("Exactly one WORKSPACE volume is required")
        if len({v.name for v in self.volumes}) != len(self.volumes):
            raise ValueError("Duplicate PVC names")
        if any(v.name in {"shm", "git-auth", "git-ca"} for v in self.volumes):
            raise ValueError("Reserved volume name")
        paths = [v.mountPath for v in self.volumes]
        if any(p in {"/git-auth", "/git-ca", "/dev/shm"} or p.startswith("/git-auth/") or p.startswith("/git-ca/") for p in paths):
            raise ValueError("Reserved mount path")
        if any(a == b or a.startswith(b + "/") or b.startswith(a + "/") for i, a in enumerate(paths) for b in paths[i + 1:]):
            raise ValueError("Volume mounts must not overlap")
        return self


class Preview(Create):
    git: Any = Field(default=None, description="Preview에서는 검증하거나 manifest에 반영하지 않습니다. Git 검증은 생성 API에서 수행합니다.")


class Delete(Input):
    volumePolicies: dict[str, Literal["RETAIN", "DELETE"]] = Field(default_factory=dict, description="삭제 요청 전용 정책. PVC 이름별 RETAIN(보존)/DELETE(삭제). 미지정 PVC는 보존합니다. 조회된 상태나 생성 정책이 아닙니다.", examples=[{"notebook-test-code":"RETAIN"}])


class Launch(Input):
    ide: Literal["jupyter", "vscode", "rstudio"] = Field(description="개발환경 종류: jupyter, vscode, rstudio.")


class GitDetail(BaseModel):
    repositoryUrl: str | None = Field(default=None, description="기존 저장소 HTTPS URL. projectName과 동시에 지정하지 않습니다. URL에 인증정보를 넣지 마세요.")
    ref: str | None = Field(default=None, description="checkout할 branch/tag/commit. 실제 존재 여부는 생성 처리에서 확인합니다.")
    directory: str | None = Field(default=None, description="Workspace 볼륨 안의 clone 디렉터리 이름.")
    projectId: int | None = Field(default=None, description="GitLab 프로젝트 ID.")
    projectPath: str | None = Field(default=None, description="그룹을 포함한 GitLab 프로젝트 경로.")
    pushEnabled: bool | None = Field(default=None, description="Notebook에 프로젝트 clone/push 인증을 연결했는지 여부. 보호 브랜치 정책은 별도로 적용됩니다.")


class NotebookAccess(BaseModel):
    ready: bool = Field(description="실행·Service 엔드포인트·라우팅이 준비되고 요청자에게 접속 권한이 있는지 여부.")
    url: str | None = Field(default=None, description="로그인 세션이 있는 브라우저용 Notebook 직접 URL. 준비되지 않으면 null.")
    loginUrl: str | None = Field(default=None, description="화면 연결 버튼에서 열 URL. Kubeflow 로그인 후 Notebook으로 이동합니다.")
    authenticationRequired: bool = Field(default=True, description="Gateway 로그인과 Profile 접근권한이 필요합니다.")
    reasonCode: str | None = Field(default=None, description="오류·불가 사유 코드. 정상 상태에서는 null.")


class NotebookDetail(BaseModel):
    notebookId: str = Field(description="실제 Notebook 식별자. 상세·시작·중지·삭제·접속 URL 경로에 사용합니다.")
    displayName: str = Field(description="화면에 표시할 Notebook 이름. notebookId와 다릅니다.", examples=["notebook-test"])
    workspaceId: str = Field(description="2차년도 확장용. 1차년도에는 생략하세요.")
    k8sNamespace: str = Field(description="실제 Notebook/PVC가 배포된 Kubernetes namespace.")
    description: str | None = Field(default=None, description="Notebook 설명.")
    ide: Literal["jupyter", "vscode", "rstudio"] = Field(description="개발환경 종류: jupyter, vscode, rstudio.")
    image: str = Field(description="GET /api/notebook-images에서 조회한 해당 IDE 이미지 주소.", examples=["ghcr.io/kubeflow/kubeflow/notebook-servers/jupyter-scipy:v1.11.0"])
    creator: str = Field(description="생성자의 인증 사용자 식별자.")
    createdAt: datetime = Field(description="등록 시각(UTC).")
    state: Literal["PENDING", "RUNNING", "STOPPED", "FAILED", "DELETED"] = Field(description="현재 관찰된 Notebook 상태.")
    desiredState: Literal["RUNNING", "STOPPED", "DELETED"] = Field(description="사용자가 요청한 목표 상태.")
    operationStatus: Literal["CREATING", "STARTING", "STOPPING", "DELETING", "FORCE_DELETING", "NONE", "FAILED", "DELETE_FAILED"] = Field(description="비동기 처리 상태. NONE은 진행 중인 작업 없음, DELETE_FAILED는 삭제 실패입니다.")
    resources: Resources = Field(description="CPU·메모리·GPU 요청과 제한.")
    volumes: list[Volume] = Field(description="연결할 PVC 목록. Workspace 1개와 선택적 Data 볼륨들.")
    conditions: list[dict] = Field(description="Pod 상태 조건 목록.")
    reasonCode: str | None = Field(default=None, description="오류·불가 사유 코드. 정상 상태에서는 null.")
    gitUrl: str | None = Field(default=None, description="Git 원격 저장소 URL.")
    gitRef: str | None = Field(default=None, description="Git checkout ref.")
    git: GitDetail = Field(description="Git 연결 상태. 인증 토큰과 Secret 내용은 반환하지 않습니다.")
    installLog: list[dict] = Field(description="설치 로그. 현재 구현은 빈 배열을 반환합니다.")
    access: NotebookAccess | None = Field(default=None, description="연결 준비 상태와 직접/로그인 URL. ready는 로그인 완료를 뜻하지 않습니다.")
    gitAuthor: dict[str, str] | None = Field(default=None, description="Git 커밋 작성자 name/email/source. SUBJECT_FALLBACK은 실제 사용자 이메일 대신 대체값입니다.")


class NotebookVolumeSummary(BaseModel):
    name: str = Field(description="PVC 이름. namespace 안에서 식별되며 EXISTING은 조회 결과의 이름을 사용합니다.", examples=["notebook-test-code"])
    namespace: str = Field(description="PVC가 속한 namespace. 다른 namespace의 동명 PVC와 별개입니다.")
    kind: Literal["WORKSPACE", "DATA"] | None = Field(default=None, description="볼륨 종류. 관리 이력이 없는 PVC는 null입니다.")
    capacity: str | None = Field(default=None, description="실제 할당 용량. Kubernetes 수량 문자열(예: 10Gi).")
    requestedStorage: str | None = Field(default=None, description="PVC가 요청한 용량 문자열.")
    storageClass: str | None = Field(default=None, description="허용된 StorageClass 이름. 생략하면 클러스터 기본값을 사용합니다.", examples=["rook-ceph-block"])
    accessModes: list[str] = Field(description="PVC의 실제 접근 모드 목록.")
    state: str = Field(description="실제 PVC 상태: Pending/Bound/Lost/Terminating/Unknown.")
    assignedNotebookIds: list[str] = Field(description="현재 사용자에게 보이는 PVC 할당 Notebook ID 목록.")
    inUse: bool = Field(description="namespace의 Pod가 해당 PVC를 사용 중인지 여부.")
    reusable: bool = Field(description="기존 PVC 선택 가능 여부. 조회는 예약이 아니며 생성 시 다시 검증합니다.")
    reasonCode: str | None = Field(default=None, description="오류·불가 사유 코드. 정상 상태에서는 null.")


class NotebookError(BaseModel):
    detail: str = Field(description="오류 사유 코드.")
