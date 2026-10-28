"""Notebook이 쓰는 PVC의 준비·정리 (reconcile에서 호출).

규칙 판단은 validator, PVC 본문은 pvc.pvc_manifest에 있고 여기는 조회·생성·삭제 흐름만 둔다.
규칙 위반은 NotebookOperationError(code)로 알리며 code가 그대로 reasonCode가 된다.
"""
from app.notebook.enums import ResourceSource, VolumePolicy
from app.notebook.k8s.client import NotebookClient
from app.notebook.model import Notebook
from app.notebook.volume.pvc import NotebookPvc, pvc_manifest
from app.notebook.volume.validator import validate_deletable, validate_pvc_created_by, validate_reusable_pvc


def ensure_volumes(row: Notebook, client: NotebookClient) -> None:
    """Notebook CR 생성 전에 PVC를 준비한다. NEW는 없으면 만들고, EXISTING은 재사용해도 되는지 확인"""
    for volume in row.spec["volumes"]:
        _ensure_volume(row, client, volume)


def delete_volumes(row: Notebook, client: NotebookClient) -> list[str]:
    """삭제 정책인 PVC 중 남아 있는 것에 삭제를 요청하고 그 이름들을 돌려준다. 빈 목록이면 전부 사라진 것.
    Notebook Pod가 모두 종료된 뒤에 호출해야 한다."""
    pvcs = _find_pvcs_to_delete(row, client)
    if not pvcs:
        return []
    validate_deletable(pvcs, client.mounted_pvc_names(row.namespace))
    _request_deletion(row, client, pvcs)
    return [pvc.name for pvc in pvcs]


def _ensure_volume(row: Notebook, client: NotebookClient, volume: dict) -> None:
    pvc = client.read_pvc(row.namespace, volume["name"])
    if volume["source"] == ResourceSource.NEW:
        _ensure_new_pvc(row, client, volume, pvc)
        return
    validate_reusable_pvc(pvc)


def _ensure_new_pvc(row: Notebook, client: NotebookClient, volume: dict, pvc: NotebookPvc | None) -> None:
    """NEW: 없으면 만든다. 이미 있으면 이전 주기에 이 Notebook이 만든 것이어야 한다"""
    if pvc is None:
        client.create_pvc(row.namespace, pvc_manifest(volume, row.id))
        return
    validate_pvc_created_by(pvc, row.id)


def _find_pvcs_to_delete(row: Notebook, client: NotebookClient) -> list[NotebookPvc]:
    """삭제 정책이 DELETE인 PVC 중 아직 존재하는 것"""
    pvcs = []
    for name in _volumes_to_delete(row):
        pvc = client.read_pvc(row.namespace, name)
        if pvc is not None:
            pvcs.append(pvc)
    return pvcs


def _volumes_to_delete(row: Notebook) -> list[str]:
    """삭제 정책이 DELETE인 PVC 이름 (미지정은 보존)"""
    return [v["name"] for v in row.spec["volumes"] if row.policies.get(v["name"], VolumePolicy.RETAIN) == VolumePolicy.DELETE]


def _request_deletion(row: Notebook, client: NotebookClient, pvcs: list[NotebookPvc]) -> None:
    """아직 삭제 요청 전인 PVC에만 삭제를 요청한다 (이미 Terminating이면 다시 보내지 않음)"""
    for pvc in pvcs:
        if not pvc.is_terminating:
            client.delete_pvc(row.namespace, pvc.name)
