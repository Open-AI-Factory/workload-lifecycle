"""Notebook 모듈의 상태·종류 값.

StrEnum이라 값 자체가 문자열이다(NotebookState.DELETED == "DELETED").
DB 컬럼·spec JSON·API 응답에는 지금과 같은 문자열로 저장·노출된다.
"""
from enum import StrEnum


class NotebookState(StrEnum):
    """관찰된 Notebook 상태 (notebooks.state, 응답 state). reconciler만 바꾼다"""
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    STOPPED = "STOPPED"
    FAILED = "FAILED"
    DELETED = "DELETED"


class NotebookDesiredState(StrEnum):
    """사용자가 요청한 목표 상태 (notebooks.desired_state). API가 바꾸고 reconcile이 읽는다. 응답에는 내보내지 않는다"""
    RUNNING = "RUNNING"
    STOPPED = "STOPPED"
    DELETED = "DELETED"


class NotebookOperation(StrEnum):
    """진행 중인 비동기 작업 (notebooks.operation, 응답 operationStatus). NONE은 진행 중인 작업 없음"""
    CREATING = "CREATING"
    STARTING = "STARTING"
    STOPPING = "STOPPING"
    DELETING = "DELETING"
    FORCE_DELETING = "FORCE_DELETING"
    NONE = "NONE"
    FAILED = "FAILED"
    DELETE_FAILED = "DELETE_FAILED"


class VolumeKind(StrEnum):
    """볼륨 용도. WORKSPACE는 코드 작업공간(git clone 위치, Notebook당 1개), DATA는 데이터 볼륨"""
    WORKSPACE = "WORKSPACE"
    DATA = "DATA"


class ResourceSource(StrEnum):
    """볼륨·Git 저장소 지정 방식. NEW는 새로 생성, EXISTING은 기존 것 사용"""
    NEW = "NEW"
    EXISTING = "EXISTING"


class VolumePolicy(StrEnum):
    """Notebook 삭제 시 PVC 처리. 지정하지 않으면 RETAIN"""
    RETAIN = "RETAIN"
    DELETE = "DELETE"


class Ide(StrEnum):
    """개발환경 종류 (Kubeflow 이미지 그룹: image / imageGroupOne / imageGroupTwo)"""
    JUPYTER = "jupyter"
    VSCODE = "vscode"
    RSTUDIO = "rstudio"


class ImageSource(StrEnum):
    """이미지 카탈로그를 어디서 읽을지 (NOTEBOOK_IMAGE_SOURCE)"""
    STATIC = "STATIC"           # NOTEBOOK_IMAGES 설정값 (Jupyter 전용)
    CONFIGMAP = "CONFIGMAP"     # Kubeflow spawner ConfigMap의 spawner_ui_config.yaml


class AccessMode(StrEnum):
    """PVC 접근 모드. ReadOnlyMany는 Pod에 읽기 전용으로 마운트한다"""
    READ_WRITE_ONCE = "ReadWriteOnce"
    READ_ONLY_MANY = "ReadOnlyMany"
    READ_WRITE_MANY = "ReadWriteMany"
