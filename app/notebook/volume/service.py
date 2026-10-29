"""볼륨(PVC) API 처리: 재사용할 PVC 목록, 생성 요청의 볼륨 검증 (HTTP 요청 스레드)."""
from app.core.config import config
from app.core.db.session import session_factory
from app.notebook.exception import unavailable_as_503
from app.notebook.k8s.client import NotebookClient
from app.notebook.volume.assignments import PvcAssignments
from app.notebook.volume.mapper import to_volume_summary
from app.notebook.volume.pvc import NotebookPvc
from app.notebook.volume.repository import find_assigned_pvc_names, find_pvc_assignments
from app.notebook.volume.spec import VolumeSpec
from app.notebook.volume.validator import validate_not_assigned, validate_not_mounted, validate_requested_volume
from app.notebook.workspace import WorkspaceContext, workspace_resolver


def list_workspace_volumes(workspace_id: str | None) -> list[dict]:
    """볼륨 목록 API: 워크스페이스(생략하면 기본)의 PVC 목록"""
    workspace = workspace_resolver.resolve(workspace_id)
    with session_factory() as db:
        return list_volumes(db, workspace)


def list_volumes(db, workspace: WorkspaceContext, client: NotebookClient | None = None) -> list[dict]:
    """워크스페이스에서 고를 수 있는 WLM PVC 목록 (이름순). 재사용할 수 없는 PVC는 reusable=false와 reasonCode로 알린다"""
    assignments = find_pvc_assignments(db, workspace.namespace, workspace.workspace_id)
    client = _cluster_client(client)
    pvcs = _list_wlm_pvcs(client, workspace.namespace)
    notebook_pvc_names = _notebook_pvc_names(client, workspace.namespace)
    mounted = _mounted_pvc_names(client, workspace.namespace)
    is_default_workspace = workspace.workspace_id == config.NOTEBOOK_DEFAULT_WORKSPACE_ID
    summaries = [to_volume_summary(pvc, workspace.namespace, assignments, pvc.name in notebook_pvc_names, pvc.name in mounted)
                 for pvc in pvcs if _is_listed(pvc, assignments, is_default_workspace)]
    return sorted(summaries, key=lambda summary: summary["name"])


def validate_volumes(db, namespace: str, volumes: list[VolumeSpec], client: NotebookClient | None = None) -> None:
    """생성 요청의 볼륨 검증 (미리보기·생성 공통, 읽기만 한다).
    다른 Notebook 할당 → 마운트 중 → 볼륨별 NEW/EXISTING 규칙 순. 클러스터 조회 실패는 503"""
    names = {volume.name for volume in volumes}
    validate_not_assigned(names, find_assigned_pvc_names(db, namespace))
    _validate_against_cluster(namespace, volumes, names, client)


@unavailable_as_503("PVC_LIST_UNAVAILABLE")
def _cluster_client(client: NotebookClient | None) -> NotebookClient:
    """테스트는 가짜 client를 넘기고, 운영에서는 클러스터 설정으로 새로 만든다 (설정 오류도 503)"""
    return client or NotebookClient()


@unavailable_as_503("PVC_LIST_UNAVAILABLE")
def _list_wlm_pvcs(client: NotebookClient, namespace: str) -> list[NotebookPvc]:
    return client.list_wlm_pvcs(namespace)


@unavailable_as_503("PVC_LIST_UNAVAILABLE")
def _notebook_pvc_names(client: NotebookClient, namespace: str) -> set[str]:
    """Notebook CR(정지된 것 포함)이 참조하는 PVC 이름. 정지된 Notebook은 Pod가 없어도 CR로 할당 여부를 안다"""
    return client.notebook_pvc_names(namespace)


@unavailable_as_503("PVC_LIST_UNAVAILABLE")
def _mounted_pvc_names(client: NotebookClient, namespace: str) -> set[str]:
    """지금 Pod(WLM 밖 포함)가 마운트하고 있는 PVC 이름"""
    return client.mounted_pvc_names(namespace)


def _is_listed(pvc: NotebookPvc, assignments: PvcAssignments, is_default_workspace: bool) -> bool:
    """WLM이 만든 PVC이고(label selector로 걸렀지만 한 번 더 확인) 이 워크스페이스에 보여줄 PVC"""
    if not pvc.is_created_by_wlm:
        return False
    return assignments.is_visible(pvc.name, is_default_workspace)


@unavailable_as_503("PVC_VALIDATION_UNAVAILABLE")
def _validate_against_cluster(namespace: str, volumes: list[VolumeSpec], names: set[str], client: NotebookClient | None) -> None:
    """클러스터의 현재 상태로 검증: 다른 Notebook CR이 참조하거나 Pod가 마운트 중인 PVC가 없고,
    볼륨마다 같은 이름의 PVC가 규칙에 맞아야 한다"""
    client = client or NotebookClient()
    validate_not_assigned(names, client.notebook_pvc_names(namespace))
    validate_not_mounted(names, client.mounted_pvc_names(namespace))
    for volume in volumes:
        validate_requested_volume(volume, client.read_pvc(namespace, volume.name))
