"""Notebook이 쓰는 PVC·Git Secret의 준비·정리 규칙 (reconcile에서 호출).

NotebookClient는 Kubernetes 호출만 하고, 어떤 PVC를 만들고 써도 되는지·지워도 되는지는 여기서 판단한다.
규칙 위반은 NotebookOperationError(code)로 알리며 code가 그대로 reasonCode가 된다.
"""
from app.notebook.errors import NotebookOperationError
from app.notebook.enums import ResourceSource, VolumePolicy


def _labels(obj) -> dict:
    return obj.metadata.labels or {}


def check_git_secret(row, client) -> None:
    """provision이 만든 Git Secret이 이 Notebook 것인지 확인 (Notebook CR 생성 직전)"""
    secret_name = (row.spec.get("git") or {}).get("credentialSecret")
    if not secret_name:
        return
    secret = client.read_secret(row.namespace, secret_name)
    if secret is None or _labels(secret).get("wlm-notebook") != row.id:
        raise NotebookOperationError("GIT_CREDENTIAL_ACCESS_DENIED")
    if "askpass" not in (secret.data or {}):
        raise NotebookOperationError("GIT_CREDENTIAL_INVALID")


def pvc_manifest(row, volume) -> dict:
    body = {"apiVersion": "v1", "kind": "PersistentVolumeClaim",
            "metadata": {"name": volume["name"], "labels": {"wlm-notebook": row.id}},
            "spec": {"accessModes": [volume["accessMode"]],
                     "resources": {"requests": {"storage": f'{volume["sizeGi"]}Gi'}}}}
    if volume.get("storageClass"):
        body["spec"]["storageClassName"] = volume["storageClass"]
    return body


def ensure_volumes(row, client) -> None:
    """NEW PVC는 없으면 만들고, 이미 있는 PVC는 이 Notebook이 써도 되는지 확인"""
    for volume in row.spec["volumes"]:
        pvc = client.read_pvc(row.namespace, volume["name"])
        if pvc is None:
            if volume["source"] != ResourceSource.NEW:
                raise NotebookOperationError("PVC_NOT_FOUND")
            client.create_pvc(row.namespace, pvc_manifest(row, volume))
            continue
        if pvc.metadata.deletion_timestamp:
            raise NotebookOperationError("PVC_TERMINATING")
        owner = _labels(pvc).get("wlm-notebook")
        # NEW: 같은 이름의 PVC가 이 Notebook 것(이전 주기에 만든 것)이 아니면 충돌
        if volume["source"] == ResourceSource.NEW and owner != row.id:
            raise NotebookOperationError("PVC_ALREADY_EXISTS")
        # EXISTING: WLM이 만든(wlm-notebook 라벨) PVC만 재사용
        if volume["source"] == ResourceSource.EXISTING and not owner:
            raise NotebookOperationError("PVC_ACCESS_DENIED")


def volumes_to_delete(row) -> list[str]:
    """삭제 정책이 DELETE인 PVC 이름 (미지정은 보존)"""
    return [v["name"] for v in row.spec["volumes"] if row.policies.get(v["name"], VolumePolicy.RETAIN) == VolumePolicy.DELETE]


def delete_volumes(row, client) -> list[str]:
    """삭제 정책인 PVC 중 남아 있는 것에 삭제를 요청하고 그 이름들을 돌려준다. 빈 목록이면 전부 사라진 것.
    Notebook Pod가 모두 종료된 뒤에 호출해야 한다."""
    pvcs = _find_pvcs_to_delete(row, client)
    if not pvcs:
        return []
    _check_deletable(pvcs, client.mounted_pvc_names(row.namespace))
    _request_deletion(row, client, pvcs)
    return [name for name, _ in pvcs]


def _find_pvcs_to_delete(row, client) -> list[tuple[str, object]]:
    """삭제 정책이 DELETE인 PVC 중 아직 존재하는 것 (이름, PVC 객체)"""
    pvcs = []
    for name in volumes_to_delete(row):
        pvc = client.read_pvc(row.namespace, name)
        if pvc is not None:
            pvcs.append((name, pvc))
    return pvcs


def _check_deletable(pvcs, mounted: set[str]) -> None:
    """WLM이 만든 PVC이고 다른 Pod(WLM 밖 포함)가 쓰고 있지 않아야 삭제한다. 아니면 NotebookOperationError"""
    for name, pvc in pvcs:
        if not _labels(pvc).get("wlm-notebook"):
            raise NotebookOperationError("PVC_ACCESS_DENIED")
        if name in mounted:
            raise NotebookOperationError("PVC_IN_USE")


def _request_deletion(row, client, pvcs) -> None:
    """아직 삭제 요청 전인 PVC에만 삭제를 요청한다 (이미 Terminating이면 다시 보내지 않음)"""
    for name, pvc in pvcs:
        if not pvc.metadata.deletion_timestamp:
            client.delete_pvc(row.namespace, name)
