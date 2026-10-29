"""볼륨(PVC) 규칙 검증. I/O 없이 받은 값만 보고 판단한다 (조회는 service·provisioner가 한다).

- 생성 요청 시점(API): 다른 Notebook 할당·마운트·NEW/EXISTING 규칙 → HTTPException
- reconcile 시점(provisioner): PVC 준비·삭제 규칙 → NotebookOperationError
"""
from fastapi import HTTPException

from app.core.config import config
from app.notebook.enums import AccessMode, ResourceSource, VolumeKind
from app.notebook.exception import NotebookOperationError
from app.notebook.volume.pvc import NotebookPvc
from app.notebook.volume.spec import VolumeSpec


def validate_volume_options(volumes: list) -> None:
    """생성 요청 볼륨의 설정값: 허용된 StorageClass만, Workspace 볼륨은 쓰기 가능해야 한다 (요청 순서대로 처음 위반에서 400).
    EXISTING의 storageClass는 쓰지 않고 실제 PVC 값으로 저장하므로 검사하지 않는다"""
    for volume in volumes:
        if volume.source == ResourceSource.NEW:
            _validate_storage_class(volume.storageClass)
        _validate_workspace_writable(volume)


def validate_not_assigned(names: set[str], assigned: set[str]) -> None:
    """다른 Notebook(중지 포함)에 할당된 PVC는 쓸 수 없다. assigned는 WLM 기록 또는 Notebook CR이 참조하는 PVC 이름"""
    if names & assigned:
        raise HTTPException(409, "PVC_ALREADY_ASSIGNED")


def validate_not_mounted(names: set[str], mounted: set[str]) -> None:
    """지금 Pod(WLM 밖 포함)가 마운트하고 있는 PVC는 쓸 수 없다"""
    if names & mounted:
        raise HTTPException(409, "PVC_IN_USE")


def validate_requested_volume(volume: VolumeSpec, pvc: NotebookPvc | None) -> None:
    """생성 요청의 볼륨 하나. pvc는 같은 이름으로 조회한 결과(없으면 None)"""
    if volume.is_new:
        _validate_new_volume(pvc)
        return
    _validate_existing_volume(volume, pvc)


def validate_pvc_created_by(pvc: NotebookPvc, notebook_id: str) -> None:
    """reconcile NEW: 이미 있는 PVC는 이전 주기에 이 Notebook이 만든 것이어야 한다"""
    if pvc.is_terminating:
        raise NotebookOperationError("PVC_TERMINATING")       # 같은 이름 PVC가 지워지는 중
    if not pvc.is_owned_by(notebook_id):
        raise NotebookOperationError("PVC_ALREADY_EXISTS")


def validate_reusable_pvc(pvc: NotebookPvc | None) -> None:
    """reconcile EXISTING: WLM이 만든, 삭제 중이 아닌 PVC가 있어야 재사용할 수 있다"""
    if pvc is None:
        raise NotebookOperationError("PVC_NOT_FOUND")
    if pvc.is_terminating:
        raise NotebookOperationError("PVC_TERMINATING")
    if not pvc.is_created_by_wlm:
        raise NotebookOperationError("PVC_ACCESS_DENIED")


def validate_pvc_not_assigned(pvc: NotebookPvc, notebook_pvc_names: set[str]) -> None:
    """reconcile 생성: 다른 Notebook CR(정지 포함)이 참조하는 PVC는 쓰지 않는다"""
    if pvc.name in notebook_pvc_names:
        raise NotebookOperationError("PVC_ALREADY_ASSIGNED")


def validate_pvc_not_mounted(pvc: NotebookPvc, mounted: set[str]) -> None:
    """reconcile 생성: 요청 검증 이후 WLM 밖 Pod가 같은 PVC를 마운트했으면 쓰지 않는다
    (RWO는 다른 노드면 Multi-Attach로 Pod가 멈추고, 같은 노드면 두 Pod가 함께 쓰게 된다)"""
    if pvc.name in mounted:
        raise NotebookOperationError("PVC_IN_USE")


def validate_not_mounted_on_restart(names: set[str], mounted: set[str]) -> None:
    """reconcile 재시작: 중지된 동안 다른 Pod(WLM 밖 포함)가 PVC를 마운트했으면 다시 띄우지 않는다
    (RWO는 다른 노드면 Multi-Attach로 Pod가 멈추고, 같은 노드면 두 Pod가 함께 쓰게 된다)"""
    if names & mounted:
        raise NotebookOperationError("PVC_IN_USE")


def validate_deletable(pvcs: list[NotebookPvc], mounted: set[str]) -> None:
    """reconcile 삭제: WLM이 만든 PVC이고 다른 Pod(WLM 밖 포함)가 쓰고 있지 않아야 지운다"""
    for pvc in pvcs:
        if not pvc.is_created_by_wlm:
            raise NotebookOperationError("PVC_ACCESS_DENIED")
        if pvc.name in mounted:
            raise NotebookOperationError("PVC_IN_USE")


def _validate_new_volume(pvc: NotebookPvc | None) -> None:
    """NEW: 같은 이름의 PVC가 없어야 한다 (실제 생성은 reconcile에서)"""
    if pvc is None:
        return
    if pvc.is_terminating:
        raise HTTPException(409, "PVC_TERMINATING")       # 같은 이름 PVC가 지워지는 중 → 잠시 후 재시도
    raise HTTPException(409, "PVC_ALREADY_EXISTS")


def _validate_existing_volume(volume: VolumeSpec, pvc: NotebookPvc | None) -> None:
    """EXISTING: WLM이 만든, 삭제 중이 아닌 PVC가 있어야 재사용할 수 있다.
    쓰기로 마운트하려면 PVC가 쓰기 가능한 접근 모드를 지원해야 한다 (ReadOnlyMany 요청은 읽기 전용 마운트라 상관없음)"""
    if pvc is None:
        raise HTTPException(404, "PVC_NOT_FOUND")
    if pvc.is_terminating:
        raise HTTPException(409, "PVC_TERMINATING")
    if not pvc.is_created_by_wlm:
        raise HTTPException(403, "PVC_ACCESS_DENIED")
    if volume.is_read_only:
        return
    if pvc.writable_access_mode is None:
        raise HTTPException(400, "PVC_ACCESS_MODE_MISMATCH")


def _validate_storage_class(storage_class: str | None) -> None:
    """생략하면 클러스터 기본값. 지정하면 NOTEBOOK_STORAGE_CLASSES에 있어야 한다"""
    if not storage_class:
        return
    if storage_class not in config.NOTEBOOK_STORAGE_CLASSES:
        raise HTTPException(400, "STORAGE_CLASS_NOT_ALLOWED")


def _validate_workspace_writable(volume) -> None:
    """코드 작업공간(WORKSPACE)은 읽기 전용으로 마운트할 수 없다"""
    if volume.kind != VolumeKind.WORKSPACE:
        return
    if volume.accessMode == AccessMode.READ_ONLY_MANY:
        raise HTTPException(400, "WORKSPACE_MUST_BE_WRITABLE")
