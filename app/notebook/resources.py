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
    """삭제 정책인 PVC 중 아직 남아 있는 것에 삭제를 요청하고, 남아 있던 이름들을 돌려준다.
    빈 목록이면 전부 사라진 것. Notebook Pod가 모두 종료된 뒤에 호출해야 한다."""
    remaining = []   # (PVC 이름, PVC 객체) 중 아직 존재하는 것
    for name in volumes_to_delete(row):
        pvc = client.read_pvc(row.namespace, name)
        if pvc is not None:
            remaining.append((name, pvc))
    if not remaining:
        return []
    mounted = client.mounted_pvc_names(row.namespace)
    for name, pvc in remaining:
        if not _labels(pvc).get("wlm-notebook"):
            raise NotebookOperationError("PVC_ACCESS_DENIED")
        # 다른 Pod(WLM 밖 포함)가 마운트 중인 PVC는 지우지 않는다
        if name in mounted:
            raise NotebookOperationError("PVC_IN_USE")
    for name, pvc in remaining:
        if not pvc.metadata.deletion_timestamp:   # 이미 삭제 요청된 것은 다시 보내지 않음
            client.delete_pvc(row.namespace, name)
    return [name for name, _ in remaining]
