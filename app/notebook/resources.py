"""Notebook이 쓰는 PVC·Git Secret의 준비·정리 규칙 (reconcile에서 호출).

NotebookClient는 Kubernetes 호출만 하고, 어떤 PVC를 만들고 써도 되는지·지워도 되는지는 여기서 판단한다.
규칙 위반은 NotebookOperationError(code)로 알리며 code가 그대로 reasonCode가 된다.
"""
from app.notebook.client import NotebookClient
from app.notebook.enums import ResourceSource, VolumePolicy
from app.notebook.errors import NotebookOperationError
from app.notebook.labels import NOTEBOOK_LABEL
from app.notebook.model import Notebook
from app.notebook.pvc import NotebookPvc


def validate_git_secret(row: Notebook, client: NotebookClient) -> None:
    """provision이 만든 Git Secret이 이 Notebook 것이고 askpass 스크립트가 있는지 확인 (Notebook CR 생성 직전)"""
    secret_name = (row.spec.get("git") or {}).get("credentialSecret")
    if not secret_name:
        return
    secret = client.read_secret(row.namespace, secret_name)
    if secret is None:
        raise NotebookOperationError("GIT_CREDENTIAL_ACCESS_DENIED")
    if not secret.is_owned_by(row.id):
        raise NotebookOperationError("GIT_CREDENTIAL_ACCESS_DENIED")
    if not secret.has_askpass:
        raise NotebookOperationError("GIT_CREDENTIAL_INVALID")


def ensure_volumes(row: Notebook, client: NotebookClient) -> None:
    """Notebook CR 생성 전에 PVC를 준비한다. NEW는 없으면 만들고, EXISTING은 재사용해도 되는지 확인"""
    for volume in row.spec["volumes"]:
        _ensure_volume(row, client, volume)


def _ensure_volume(row: Notebook, client: NotebookClient, volume: dict) -> None:
    pvc = client.read_pvc(row.namespace, volume["name"])
    if volume["source"] == ResourceSource.NEW:
        _ensure_new_pvc(row, client, volume, pvc)
        return
    _validate_existing_pvc(pvc)


def _ensure_new_pvc(row: Notebook, client: NotebookClient, volume: dict, pvc: NotebookPvc | None) -> None:
    """NEW: 없으면 만든다. 이미 있으면 이전 주기에 이 Notebook이 만든 것이어야 한다"""
    if pvc is None:
        client.create_pvc(row.namespace, _pvc_manifest(row, volume))
        return
    if pvc.is_terminating:
        raise NotebookOperationError("PVC_TERMINATING")       # 같은 이름 PVC가 지워지는 중
    if not pvc.is_owned_by(row.id):
        raise NotebookOperationError("PVC_ALREADY_EXISTS")


def _validate_existing_pvc(pvc: NotebookPvc | None) -> None:
    """EXISTING: WLM이 만든, 삭제 중이 아닌 PVC가 있어야 재사용할 수 있다"""
    if pvc is None:
        raise NotebookOperationError("PVC_NOT_FOUND")
    if pvc.is_terminating:
        raise NotebookOperationError("PVC_TERMINATING")
    if not pvc.is_created_by_wlm:
        raise NotebookOperationError("PVC_ACCESS_DENIED")


def _pvc_manifest(row: Notebook, volume: dict) -> dict:
    body = {"apiVersion": "v1", "kind": "PersistentVolumeClaim",
            "metadata": {"name": volume["name"], "labels": {NOTEBOOK_LABEL: row.id}},
            "spec": {"accessModes": [volume["accessMode"]],
                     "resources": {"requests": {"storage": f'{volume["sizeGi"]}Gi'}}}}
    if volume.get("storageClass"):
        body["spec"]["storageClassName"] = volume["storageClass"]
    return body


def volumes_to_delete(row: Notebook) -> list[str]:
    """삭제 정책이 DELETE인 PVC 이름 (미지정은 보존)"""
    return [v["name"] for v in row.spec["volumes"] if row.policies.get(v["name"], VolumePolicy.RETAIN) == VolumePolicy.DELETE]


def delete_volumes(row: Notebook, client: NotebookClient) -> list[str]:
    """삭제 정책인 PVC 중 남아 있는 것에 삭제를 요청하고 그 이름들을 돌려준다. 빈 목록이면 전부 사라진 것.
    Notebook Pod가 모두 종료된 뒤에 호출해야 한다."""
    pvcs = _find_pvcs_to_delete(row, client)
    if not pvcs:
        return []
    _validate_deletable(pvcs, client.mounted_pvc_names(row.namespace))
    _request_deletion(row, client, pvcs)
    return [pvc.name for pvc in pvcs]


def _find_pvcs_to_delete(row: Notebook, client: NotebookClient) -> list[NotebookPvc]:
    """삭제 정책이 DELETE인 PVC 중 아직 존재하는 것"""
    pvcs = []
    for name in volumes_to_delete(row):
        pvc = client.read_pvc(row.namespace, name)
        if pvc is not None:
            pvcs.append(pvc)
    return pvcs


def _validate_deletable(pvcs: list[NotebookPvc], mounted: set[str]) -> None:
    """WLM이 만든 PVC이고 다른 Pod(WLM 밖 포함)가 쓰고 있지 않아야 삭제한다. 아니면 NotebookOperationError"""
    for pvc in pvcs:
        if not pvc.is_created_by_wlm:
            raise NotebookOperationError("PVC_ACCESS_DENIED")
        if pvc.name in mounted:
            raise NotebookOperationError("PVC_IN_USE")


def _request_deletion(row: Notebook, client: NotebookClient, pvcs: list[NotebookPvc]) -> None:
    """아직 삭제 요청 전인 PVC에만 삭제를 요청한다 (이미 Terminating이면 다시 보내지 않음)"""
    for pvc in pvcs:
        if not pvc.is_terminating:
            client.delete_pvc(row.namespace, pvc.name)
