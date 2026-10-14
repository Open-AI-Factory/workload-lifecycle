from typing import Annotated
from fastapi import APIRouter, Body, Depends, HTTPException, Query, Path
from sqlalchemy import select
from app.core.config import config
from app.core.db.session import session_factory
from app.notebook.auth import principal
from app.notebook.model import Notebook
from app.notebook.schema import Create, Preview, Delete, Launch, NotebookDetail, NotebookError, NotebookVolumeSummary
from app.notebook.service import action, create, owned, read, prepare
from app.notebook.catalog import images
from app.notebook.cluster import manifest
from app.notebook.workspace import workspace_resolver

NotebookId = Annotated[str, Path(description="생성 응답의 notebookId. displayName이 아닙니다.", examples=["nb-855e4c84c97744718497"])]

notebook_router = APIRouter(prefix="/api", tags=["Notebook"], responses={
    status: {"model": NotebookError, "description": description}
    for status, description in {400: "입력값 또는 설정이 올바르지 않습니다", 401: "Bearer JWT가 없거나 유효하지 않습니다", 403: "작업 권한 또는 대상 접근 권한이 없습니다",
                                404: "Notebook을 찾을 수 없습니다", 409: "현재 상태에서 작업할 수 없거나 다른 작업이 진행 중입니다", 503: "필수 설정 또는 외부 서비스 연결을 사용할 수 없습니다"}.items()})


@notebook_router.get("/notebook-images", summary="Notebook 컨테이너 이미지 목록 조회",
    description="Notebook 생성 시 선택할 수 있는 등록 이미지 목록을 반환합니다. 기본적으로 Kubeflow Jupyter Web App ConfigMap을 읽습니다. 응답의 source는 목록 출처, items의 value는 생성 요청에 넣을 이미지 주소, ide는 개발환경 종류, default는 기본 이미지 여부입니다. 필요 권한: resource:read. Notebook이나 PVC를 생성하지 않습니다.")
def image_list(user=Depends(principal)):
    user.require("resource:read")
    return {"source": config.NOTEBOOK_IMAGE_SOURCE, "items": images()}


@notebook_router.get("/notebook-volumes", response_model=list[NotebookVolumeSummary], summary="본인 소유 PVC 목록 및 재사용 가능 여부 조회",
    description="접근 가능한 namespace의 본인 소유(wlm-owner 라벨) PVC를 조회합니다. 용량·StorageClass·AccessMode·상태·Notebook 할당·Pod 사용 여부를 반환합니다. reusable=true인 PVC는 생성 요청에서 source=EXISTING으로 선택할 수 있습니다. 삭제한 Notebook의 보존 PVC도 표시합니다. kind는 관리 이력이 없으면 null입니다. 1차년도에는 workspaceId를 생략하세요. 필요 권한: resource:read. 조회는 PVC를 예약하지 않으며 생성 시 다시 검증합니다.")
def volume_list(workspace_id: str | None = Query(default=None, alias="workspaceId", min_length=1, max_length=128), user=Depends(principal)):
    user.require("resource:read")
    workspace = workspace_resolver.resolve(workspace_id, user)
    from app.notebook.volumes import list_volumes
    with session_factory() as db:
        return list_volumes(db, workspace, user)


@notebook_router.post("/notebooks/preview", summary="Notebook 생성 스펙 미리보기",
    description="이미지·자원·볼륨 및 PVC 충돌을 검증하고 Git 초기화를 제외한 Notebook manifest를 반환합니다. git 입력은 검증하지 않으며 manifest에도 반영하지 않습니다. Git 형식·권한·서버 설정 검증은 실제 생성 API에서 수행합니다. 실제 리소스나 DB 레코드는 생성하지 않습니다. 반환 ID는 미리보기용입니다. 필요 권한: notebook:create. 1차년도에는 workspaceId를 생략하세요.")
def preview(body: Preview, user=Depends(principal)):
    name, spec, workspace = prepare(body, user, validate_git=False)
    from app.notebook.volumes import validate_volumes
    with session_factory() as db:
        validate_volumes(db, workspace.namespace, spec)
    return {"notebookId": name, "workspaceId": workspace.workspace_id,
            "manifest": manifest(name, workspace.namespace, spec, config.NOTEBOOK_GIT_IMAGE)}


@notebook_router.get("/notebooks", response_model=list[NotebookDetail], response_model_exclude_unset=True,
    summary="Notebook 목록 조회",
    description="현재 사용자와 테넌트 범위의 삭제되지 않은 Notebook 목록을 반환합니다. notebook:manage 권한이 있으면 접근 가능한 범위에서 다른 소유자의 Notebook도 조회합니다. 필요 권한: resource:read. 1차년도에는 workspaceId를 생략하면 됩니다. 2차년도 워크스페이스 기능 활성화 시 해당 워크스페이스의 목록을 조회합니다.")
def listing(workspace_id: str | None = Query(default=None, alias="workspaceId", min_length=1, max_length=128), user=Depends(principal)):
    user.require("resource:read")
    workspace_id = workspace_id or config.NOTEBOOK_DEFAULT_WORKSPACE_ID
    workspace_resolver.authorize(workspace_id, user)
    with session_factory() as db:
        query = select(Notebook).where(Notebook.state != "DELETED", Notebook.workspace_id == workspace_id)
        tenant = Notebook.spec["tenantId"].as_string()
        query = query.where(tenant == user.tenant_id if user.tenant_id is not None else tenant.is_(None))
        if "notebook:manage" not in user.permissions:
            query = query.where(Notebook.owner == user.owner)
        return [read(row, user) for row in db.scalars(query).all()]


@notebook_router.post("/notebooks", status_code=201, response_model=NotebookDetail, response_model_exclude_unset=True,
    summary="Notebook 생성 요청",
    description="등록 이미지, CPU·메모리·GPU, Workspace/Data PVC 및 선택적 Git 설정으로 Notebook 생성을 요청합니다. DB에 요청을 저장한 뒤 201을 반환하며 실제 Kubeflow 리소스·PVC·GitLab 연결은 비동기로 처리됩니다. 201은 실행 준비 완료를 뜻하지 않습니다. 응답 notebookId로 상세를 조회하여 state=RUNNING, operationStatus=NONE을 확인하세요. 실패 원인은 reasonCode로 확인합니다. 필요 권한: notebook:create. GitLab 신규 저장소 생성은 notebook:git-create 및 서버의 GitLab 토큰 정책 설정이 필요합니다. 1차년도에는 workspaceId를 생략하세요.")
def creation(body: Create, user=Depends(principal)):
    return create(body, user)


@notebook_router.get("/notebooks/{notebook_id}", response_model=NotebookDetail, response_model_exclude_unset=True,
    summary="Notebook 상세 및 처리 상태 조회",
    description="notebook_id에 생성 응답의 notebookId를 전달합니다. 자원·볼륨·Git 정보와 관찰된 state, 요청 목표 desiredState, 진행 작업 operationStatus, 실패 reasonCode를 반환합니다. 생성·시작·중지·삭제 요청 이후 이 API를 반복 조회하여 완료를 확인합니다. 삭제가 완료되면 404를 반환합니다. 필요 권한: resource:read 및 해당 Notebook 접근 권한.")
def detail(notebook_id: NotebookId, user=Depends(principal)):
    user.require("resource:read")
    with session_factory() as db:
        return read(owned(db, notebook_id, user), user)


@notebook_router.post("/notebooks/{notebook_id}/start", status_code=202, response_model=NotebookDetail, response_model_exclude_unset=True,
    summary="Notebook 시작·재시작 요청",
    description="중지된 Notebook의 실행을 요청하고 기존 PVC를 다시 마운트합니다. 기존 코드와 데이터를 보존합니다. 202는 요청 접수이며 상세 조회에서 RUNNING/NONE을 확인해야 실행 완료입니다. 다른 작업 진행 중에는 409가 발생할 수 있습니다. 필요 권한: notebook:start 및 대상 접근 권한.")
def start(notebook_id: NotebookId, user=Depends(principal)):
    return action(notebook_id, user, "RUNNING")


@notebook_router.post("/notebooks/{notebook_id}/stop", status_code=202, response_model=NotebookDetail, response_model_exclude_unset=True,
    summary="Notebook 중지 요청 — PVC 보존",
    description="Notebook 실행 Pod를 종료하도록 요청합니다. Workspace/Data PVC는 삭제하지 않아 코드와 데이터를 유지합니다. 202 반환 후 상세 조회에서 STOPPED/NONE을 확인하세요. 필요 권한: notebook:stop 및 대상 접근 권한.")
def stop(notebook_id: NotebookId, user=Depends(principal)):
    return action(notebook_id, user, "STOPPED")


@notebook_router.delete("/notebooks/{notebook_id}", status_code=202, response_model=NotebookDetail, response_model_exclude_unset=True,
    summary="Notebook 삭제 요청 — 볼륨별 보존·삭제 선택",
    description='실행 종료 확인 → Notebook 리소스 삭제 → 선택한 PVC 정리 순서로 비동기 처리합니다. 본문을 생략하거나 정책을 지정하지 않은 PVC는 보존합니다. 예: {"volumePolicies":{"code-pvc":"RETAIN","data-pvc":"DELETE"}}. 정책 키는 실제 PVC 이름입니다. 필요 권한: notebook:delete; PVC 삭제 선택 시 notebook:volume-delete도 필요합니다. 202는 접수이며 삭제 완료 후 상세 조회는 404입니다. 관리형 GitLab 토큰과 Secret은 정리하지만 원격 저장소는 보존합니다. PVC 삭제 시 실제 저장 데이터 처리도 StorageClass의 reclaim policy에 따릅니다.')
def delete(notebook_id: NotebookId, body: Delete = Body(default_factory=Delete), user=Depends(principal)):
    return action(notebook_id, user, "DELETED", body.volumePolicies)


@notebook_router.post("/notebooks/{notebook_id}/force-delete", status_code=202, response_model=NotebookDetail, response_model_exclude_unset=True,
    summary="삭제 실패 Notebook 강제 삭제 요청",
    description="일반 삭제가 operationStatus=DELETE_FAILED 상태인 경우에만 사용할 수 있습니다. notebook:force-delete 권한이 없는 토큰은 PERMISSION_DENIED(403)를 반환합니다. 기본 로컬 테스트 토큰에는 이 권한이 포함되지 않습니다. 기존에 승인된 볼륨 보존·삭제 정책을 유지하면서 리소스 삭제와 Pod 종료 유예시간 단축을 요청합니다. PVC 보호 finalizer는 임의로 제거하지 않습니다. 202 반환 후 상세 조회로 결과를 확인하세요. 필요 권한: notebook:force-delete 및 대상 접근 권한.")
def force_delete(notebook_id: NotebookId, user=Depends(principal)):
    return action(notebook_id, user, "DELETED", force=True)


@notebook_router.post("/notebooks/{notebook_id}/launch", summary="실행 중인 Notebook IDE 접속 URL 조회",
    description='본문의 ide에 해당 Notebook의 개발환경 종류(jupyter/vscode/rstudio)를 전달합니다. RUNNING 상태이고 진행 중인 작업이 없는 경우 서버가 구성한 HTTP/HTTPS 직접 URL과 로그인 후 이동할 loginUrl을 반환합니다. 화면의 연결 버튼은 loginUrl을 사용하세요. Notebook을 시작하는 API가 아닙니다. 준비되지 않았으면 409, ide가 다르면 400, Gateway 설정이 없으면 503입니다. 필요 권한: notebook:access 및 대상 접근 권한. 실제 URL 접근 인증은 Gateway에서도 적용되어야 합니다.')
def launch(notebook_id: NotebookId, body: Launch, user=Depends(principal)):
    user.require("notebook:access")
    with session_factory() as db:
        row = owned(db, notebook_id, user)
        if row.state != "RUNNING" or row.operation != "NONE":
            raise HTTPException(409, "NOTEBOOK_NOT_READY")
        if body.ide != row.spec["ide"]:
            raise HTTPException(400, "IDE_MISMATCH")
        from app.notebook.access import access_info
        access = access_info(row, user)
        if not access["ready"]:
            raise HTTPException(503 if access["reasonCode"] == "NOTEBOOK_GATEWAY_NOT_CONFIGURED" else 409, access["reasonCode"])
        return {"ide": body.ide, **access}
