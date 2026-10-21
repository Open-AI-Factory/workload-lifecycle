import re
from datetime import datetime
from typing import Any, Literal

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
    source: Literal["NEW", "EXISTING"] = Field(default="NEW", description="NEW는 새 PVC 생성, EXISTING은 GET /api/notebook-volumes에서 reusable=true인 기존 PVC 재사용입니다.")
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
    """저장소 기본 브랜치를 Workspace 볼륨의 project 디렉터리(/home/jovyan/project 등)에 clone합니다."""
    source: Literal["NEW", "EXISTING"] = Field(description="NEW는 새 GitLab 저장소 생성, EXISTING은 GET /api/notebook-repositories에서 available=true인 기존 저장소 사용입니다. volumes[].source와 같은 방식입니다.")
    projectName: str = Field(min_length=1, max_length=255, description="관리 그룹({GITLAB_NAMESPACE_PATH}) 바로 아래 저장소 이름(경로). NEW는 소문자·숫자·하이픈 41자 이내이며 이미 있으면 409, EXISTING은 목록의 projectName을 그대로 사용합니다.", examples=["notebook-test"])

    @model_validator(mode="after")
    def name(self):
        if self.source == "NEW":
            if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,40}", self.projectName):
                raise ValueError("New projectName must be 1-41 lowercase letters, digits or hyphens")
        # GitLab 프로젝트 경로 규칙 (슬래시 불가: 관리 그룹 바로 아래만 사용)
        elif (not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", self.projectName)
              or self.projectName.endswith((".git", ".atom")) or ".." in self.projectName):
            raise ValueError("Invalid existing projectName")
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
    ide: Literal["jupyter", "vscode", "rstudio"] = Field(default="jupyter", description="개발환경 종류: jupyter, vscode, rstudio.")
    image: str = Field(description="GET /api/notebook-images에서 조회한 해당 IDE 이미지 주소.", examples=["ghcr.io/kubeflow/kubeflow/notebook-servers/jupyter-scipy:v1.11.0"])
    resources: Resources = Field(default_factory=Resources, description="CPU·메모리·GPU 요청과 제한.")
    volumes: list[Volume] = Field(description="연결할 PVC 목록. Workspace 1개와 선택적 Data 볼륨들.")
    git: Git = Field(description="연결할 GitLab 저장소(필수). 저장소 1개에는 삭제되지 않은 Notebook 1개만 연결할 수 있습니다. 토큰 값은 요청하지 않습니다.")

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
    source: Literal["NEW", "EXISTING"] | None = Field(default=None, description="생성 요청 시 저장소 선택 방식.")
    projectName: str | None = Field(default=None, description="관리 그룹 아래 저장소 이름(경로).")
    repositoryUrl: str | None = Field(default=None, description="clone에 사용하는 GitLab HTTPS 주소.")
    ref: str | None = Field(default=None, description="checkout한 브랜치(저장소 기본 브랜치).")
    directory: str | None = Field(default=None, description="Workspace 볼륨 안의 clone 디렉터리 이름(project 고정).")
    projectId: int | None = Field(default=None, description="GitLab 프로젝트 ID.")
    projectPath: str | None = Field(default=None, description="그룹을 포함한 GitLab 프로젝트 경로.")
    pushEnabled: bool | None = Field(default=None, description="Notebook에 프로젝트 clone/push 인증을 연결했는지 여부. 보호 브랜치 정책은 별도로 적용됩니다.")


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
    ide: Literal["jupyter", "vscode", "rstudio"] = Field(description="개발환경 종류: jupyter, vscode, rstudio.")
    image: str = Field(description="GET /api/notebook-images에서 조회한 해당 IDE 이미지 주소.", examples=["ghcr.io/kubeflow/kubeflow/notebook-servers/jupyter-scipy:v1.11.0"])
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
    gitAuthor: dict[str, str] | None = Field(default=None, description="Git 커밋 작성자 name/email/source. 1차년도에는 서버 설정값(source=CONFIG)을 사용합니다.")


class NotebookVolumeSummary(BaseModel):
    name: str = Field(description="PVC 이름. namespace 안에서 식별되며 EXISTING은 조회 결과의 이름을 사용합니다.", examples=["notebook-test-code"])
    namespace: str = Field(description="PVC가 속한 namespace. 다른 namespace의 동명 PVC와 별개입니다.")
    kind: Literal["WORKSPACE", "DATA"] | None = Field(default=None, description="볼륨 종류. 관리 이력이 없는 PVC는 null입니다.")
    capacity: str | None = Field(default=None, description="실제 할당 용량. Kubernetes 수량 문자열(예: 10Gi).")
    requestedStorage: str | None = Field(default=None, description="PVC가 요청한 용량 문자열.")
    storageClass: str | None = Field(default=None, description="허용된 StorageClass 이름. 생략하면 클러스터 기본값을 사용합니다.", examples=["rook-ceph-block"])
    accessModes: list[str] = Field(description="PVC의 실제 접근 모드 목록.")
    state: str = Field(description="실제 PVC 상태: Pending/Bound/Lost/Terminating/Unknown.")
    assignedNotebookIds: list[str] = Field(description="조회한 워크스페이스에서 이 PVC를 할당한 Notebook ID 목록.")
    inUse: bool = Field(description="namespace의 Pod가 해당 PVC를 사용 중인지 여부.")
    reusable: bool = Field(description="기존 PVC 선택 가능 여부. 조회는 예약이 아니며 생성 시 다시 검증합니다.")
    reasonCode: str | None = Field(default=None, description="오류·불가 사유 코드. 정상 상태에서는 null.")


class NotebookRepositorySummary(BaseModel):
    projectName: str = Field(description="저장소 이름(경로). 생성 요청에 git.source=EXISTING, git.projectName으로 그대로 넣습니다.", examples=["notebook-test"])
    projectId: int = Field(description="GitLab 프로젝트 ID (참고용).", examples=[42])
    name: str = Field(description="GitLab 프로젝트 표시 이름.")
    projectPath: str = Field(description="그룹을 포함한 GitLab 프로젝트 경로.", examples=["default/notebook-test"])
    description: str | None = Field(default=None, description="GitLab 프로젝트 설명.")
    defaultBranch: str | None = Field(default=None, description="기본 브랜치. Notebook에는 이 브랜치가 clone됩니다. 빈 저장소는 null입니다.")
    webUrl: str | None = Field(default=None, description="GitLab 웹 주소.")
    lastActivityAt: datetime | None = Field(default=None, description="마지막 활동 시각.")
    available: bool = Field(description="새 Notebook을 연결할 수 있는지 여부. 삭제되지 않은 Notebook이 이미 연결돼 있으면 false입니다.")
    notebookId: str | None = Field(default=None, description="이미 연결된 Notebook ID. available=true면 null입니다.")
    reasonCode: str | None = Field(default=None, description="선택 불가 사유 코드(GIT_REPOSITORY_IN_USE, GIT_REPOSITORY_EMPTY). 선택 가능하면 null입니다.")


class NotebookError(BaseModel):
    detail: str = Field(description="오류 사유 코드.")
