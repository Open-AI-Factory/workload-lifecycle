"""Notebook 요청 규칙 검증 (생성·시작·중지·삭제·접속). I/O 없이 받은 값만 보고 판단한다."""
from fastapi import HTTPException

from app.core.config import config
from app.notebook.enums import NotebookDesiredState, NotebookOperation, NotebookState
from app.notebook.notebook.model import Notebook
from app.notebook.notebook.schema import Resources


def validate_resource_limits(resources: Resources) -> None:
    """요청량·상한 중 큰 값이 서버 상한(NOTEBOOK_MAX_*)을 넘으면 400"""
    if max(resources.cpu, resources.cpuLimit or resources.cpu) > config.NOTEBOOK_MAX_CPU:
        raise HTTPException(400, "RESOURCE_LIMIT_EXCEEDED")
    if max(resources.memoryGi, resources.memoryLimitGi or resources.memoryGi) > config.NOTEBOOK_MAX_MEMORY_GI:
        raise HTTPException(400, "RESOURCE_LIMIT_EXCEEDED")
    if resources.gpu > config.NOTEBOOK_MAX_GPU:
        raise HTTPException(400, "RESOURCE_LIMIT_EXCEEDED")


def validate_git_image(git_image: str) -> None:
    """Git clone init container 이미지(NOTEBOOK_GIT_IMAGE)가 설정돼 있어야 Git 연결 Notebook을 만들 수 있다"""
    if not git_image:
        raise HTTPException(400, "GIT_CONFIGURATION_INVALID")


def validate_notebook_found(row: Notebook | None) -> None:
    """없거나 삭제가 끝난 Notebook은 404"""
    if row is None:
        raise HTTPException(404, "NOTEBOOK_NOT_FOUND")
    if row.state == NotebookState.DELETED:
        raise HTTPException(404, "NOTEBOOK_NOT_FOUND")


def validate_action(row: Notebook, desired: str, policies: dict | None, force: bool) -> None:
    """지금 상태에서 시작·중지·삭제를 받을 수 있는지. 위반이면 409(진행 중) 또는 400(모르는 볼륨)"""
    _validate_force(row, force)
    if desired == NotebookDesiredState.DELETED:
        _validate_delete(row, policies)
        return
    _validate_start_or_stop(row)


def _validate_force(row: Notebook, force: bool) -> None:
    """강제 삭제는 일반 삭제가 실패(DELETE_FAILED)한 뒤에만"""
    if not force:
        return
    if row.operation != NotebookOperation.DELETE_FAILED:
        raise HTTPException(409, "FORCE_REQUIRES_DELETE_FAILURE")


def _validate_delete(row: Notebook, policies: dict | None) -> None:
    """이미 삭제 중이면 409. 볼륨 정책은 이 Notebook의 볼륨에만 줄 수 있다"""
    if row.is_deleting:
        raise HTTPException(409, "NOTEBOOK_DELETION_IN_PROGRESS")
    if policies is None:
        return
    if set(policies) - row.notebook_spec.volume_names:
        raise HTTPException(400, "UNKNOWN_VOLUME")


def _validate_start_or_stop(row: Notebook) -> None:
    """삭제를 요청받은 뒤에는 시작·중지할 수 없고, 다른 작업이 진행 중이어도 안 된다"""
    if row.is_delete_requested:
        raise HTTPException(409, "NOTEBOOK_DELETION_IN_PROGRESS")
    if not row.accepts_operation:
        raise HTTPException(409, "NOTEBOOK_OPERATION_IN_PROGRESS")


def validate_launch(row: Notebook, ide: str) -> None:
    """접속 URL 요청: 실행 중이고 진행 중인 작업이 없어야 하며(409), IDE가 Notebook과 같아야 한다(400)"""
    if row.state != NotebookState.RUNNING:
        raise HTTPException(409, "NOTEBOOK_NOT_READY")
    if row.operation != NotebookOperation.NONE:
        raise HTTPException(409, "NOTEBOOK_NOT_READY")
    if ide != row.notebook_spec.ide:
        raise HTTPException(400, "IDE_MISMATCH")


def validate_access_ready(access: dict) -> None:
    """접속 정보가 준비되지 않았으면 reasonCode로 실패. Gateway 설정이 없으면 503, 그 외(경로 준비 중 등)는 409"""
    if access["ready"]:
        return
    if access["reasonCode"] == "NOTEBOOK_GATEWAY_NOT_CONFIGURED":
        raise HTTPException(503, access["reasonCode"])
    raise HTTPException(409, access["reasonCode"])
