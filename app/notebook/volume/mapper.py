"""PVC → 볼륨 목록 응답(NotebookVolumeSummary) 매핑."""
from app.notebook.volume.assignments import PvcAssignments
from app.notebook.volume.pvc import NotebookPvc


def to_volume_summary(pvc: NotebookPvc, namespace: str, assignments: PvcAssignments, used_by_notebook: bool,
                      in_use: bool) -> dict:
    """목록 응답 한 건. reusable=true인 PVC의 name을 생성 요청 volumes(source=EXISTING)에 넣는다.
    used_by_notebook: Notebook CR(정지 포함)이 참조 중. 그 Notebook 이름은 응답에 노출하지 않는다"""
    assigned = assignments.is_assigned(pvc.name) or used_by_notebook
    reason = _unavailable_reason(pvc, assigned, in_use)
    return {"name": pvc.name, "namespace": namespace, "kind": assignments.kind_of(pvc.name),
            "capacity": pvc.capacity, "requestedStorage": pvc.requested_storage,
            "storageClass": pvc.storage_class, "accessModes": pvc.access_modes, "state": pvc.state,
            "assignedNotebookIds": assignments.visible_notebook_ids(pvc.name), "inUse": in_use,
            "reusable": reason is None, "reasonCode": reason}


def _unavailable_reason(pvc: NotebookPvc, assigned: bool, in_use: bool) -> str | None:
    """재사용할 수 없는 이유. 위에서부터 처음 걸리는 하나만 돌려준다"""
    if pvc.is_terminating:
        return "PVC_TERMINATING"
    if assigned:
        return "PVC_ALREADY_ASSIGNED"      # 삭제되지 않은 WLM Notebook 또는 Notebook CR(중지 포함)이 쓰는 중
    if in_use:
        return "PVC_IN_USE"                # WLM 밖 Pod가 마운트 중
    if not pvc.is_bound:
        return "PVC_NOT_BOUND"
    return None
