from fastapi import HTTPException
from sqlalchemy import select
from app.notebook.model import Notebook
from app.notebook.client import NotebookClient
from app.core.config import config
from app.notebook.enums import NotebookState, ResourceSource
from app.notebook.labels import NOTEBOOK_LABEL
from app.notebook.pvc import NotebookPvc


def list_volumes(db, workspace, client=None):
    # ───────── 1단계: DB ─────────
    # 이 namespace의 Notebook 기록 전부 (삭제된 것 포함)
    rows = db.scalars(select(Notebook).where(Notebook.namespace == workspace.namespace)).all()

    # 1-1. 조회한 워크스페이스의 Notebook만 골라냄
    my_rows = []
    for r in rows:
        if r.workspace_id == workspace.workspace_id:
            my_rows.append(r)

    # 1-2. PVC 이름별 정보 정리
    my_pvc_names = set()      # 원본 visible_names : 이 워크스페이스 Notebook이 썼던 PVC
    other_pvc_names = set()   # 원본 foreign_names : 다른 워크스페이스 Notebook이 썼던 PVC
    pvc_kind = {}             # 원본 kinds         : {PVC이름: VolumeKind 값}
    pvc_assigned_to = {}      # 원본 assignments   : {PVC이름: [이 PVC를 쓰는, 삭제 안 된 Notebook ID들]}

    for row in rows:
        for volume in row.spec["volumes"]:      # Notebook 하나에 PVC가 여러 개(코드용/데이터용)
            name = volume["name"]
            if row in my_rows:
                my_pvc_names.add(name)
                pvc_kind[name] = volume["kind"]
            else:
                other_pvc_names.add(name)
            if row.state != NotebookState.DELETED:           # 삭제된 Notebook은 PVC를 점유하지 않은 것으로 봄
                if name not in pvc_assigned_to:
                    pvc_assigned_to[name] = []
                pvc_assigned_to[name].append(row.id)   # 워크스페이스 구분 없이 전부 기록

    # ───────── 2단계: Kubernetes ─────────
    try:
        client = client or NotebookClient()   # 테스트에서는 가짜 client를 넘기고, 운영에서는 진짜를 씀
        # kubectl get pvc -n <ns> -l wlm-notebook  (WLM이 만든 PVC만, NOTEBOOK_LABEL)
        pvcs = client.list_wlm_pvcs(workspace.namespace)
        # 지금 namespace의 Pod가 실제로 마운트하고 있는 PVC 이름들
        mounted = client.mounted_pvc_names(workspace.namespace)
    except Exception:
        raise HTTPException(503, "PVC_LIST_UNAVAILABLE") from None

    # ───────── 3단계: 합쳐서 판정 ─────────
    result = []
    for pvc in pvcs:
        name = pvc.metadata.name

        # (a) 라벨 재확인: label_selector로 이미 걸렀지만 한 번 더 확인하는 안전장치
        labels = pvc.metadata.labels or {}
        if not labels.get(NOTEBOOK_LABEL):
            continue

        # (b) 이 워크스페이스 기록이 없는 PVC(옛날에 만든 것 등)는 조건부로만 보여줌
        if name not in my_pvc_names:
            is_default_workspace = workspace.workspace_id == config.NOTEBOOK_DEFAULT_WORKSPACE_ID
            if name in other_pvc_names or not is_default_workspace:
                continue          # 다른 워크스페이스 기록에 있거나 기본 워크스페이스가 아니면 숨김

        # (c) 상태
        if pvc.metadata.deletion_timestamp:     # 삭제 요청이 들어간 PVC
            state = "Terminating"
        else:
            state = pvc.status.phase or "Unknown"   # Pending / Bound / Lost

        assigned = pvc_assigned_to.get(name, [])    # 이 PVC를 쓰는 Notebook (워크스페이스 무관)
        in_use = name in mounted

        # (d) 재사용 불가 사유: 위에서부터 처음 걸리는 하나만 남김
        if state == "Terminating":
            reason = "PVC_TERMINATING"
        elif assigned:                     # 리스트가 비어 있지 않으면 True
            reason = "PVC_ALREADY_ASSIGNED"
        elif in_use:
            reason = "PVC_IN_USE"
        elif state != "Bound":
            reason = "PVC_NOT_BOUND"
        else:
            reason = None                  # 문제 없음 → 재사용 가능

        # (e) 응답 한 건
        result.append({
            "name": name,
            "namespace": workspace.namespace,
            "kind": pvc_kind.get(name),                                   # 기록이 없으면 None
            "capacity": (pvc.status.capacity or {}).get("storage"),       # 실제 할당 용량
            "requestedStorage": (pvc.spec.resources.requests or {}).get("storage"),  # 요청 용량
            "storageClass": pvc.spec.storage_class_name,
            "accessModes": pvc.spec.access_modes or [],
            "state": state,
            "assignedNotebookIds": [r.id for r in my_rows if r.id in assigned],  # ⚠ 이 워크스페이스 Notebook ID만 노출
            "inUse": in_use,
            "reusable": reason is None,
            "reasonCode": reason,
        })

    return sorted(result, key=lambda v: v["name"])   # PVC 이름순 정렬


def validate_volumes(db, namespace, spec, client=None):
    """Read-only preflight, shared by preview and locked creation."""
    names = {v["name"] for v in spec["volumes"]}
    rows = db.scalars(select(Notebook).where(Notebook.namespace == namespace, Notebook.state != NotebookState.DELETED)).all()
    if any(names.intersection(v["name"] for v in row.spec["volumes"]) for row in rows):
        raise HTTPException(409, "PVC_ALREADY_ASSIGNED")
    try:
        client = client or NotebookClient()
        if names & client.mounted_pvc_names(namespace):
            raise HTTPException(409, "PVC_IN_USE")
        for volume in spec["volumes"]:
            _validate_requested_volume(volume, client.read_pvc(namespace, volume["name"]))
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(503, "PVC_VALIDATION_UNAVAILABLE") from None


def _validate_requested_volume(volume: dict, pvc: NotebookPvc | None) -> None:
    if volume["source"] == ResourceSource.NEW:
        _validate_new_volume(pvc)
        return
    _validate_existing_volume(pvc)


def _validate_new_volume(pvc: NotebookPvc | None) -> None:
    """NEW: 같은 이름의 PVC가 없어야 한다 (실제 생성은 reconcile에서)"""
    if pvc is None:
        return
    if pvc.is_terminating:
        raise HTTPException(409, "PVC_TERMINATING")       # 같은 이름 PVC가 지워지는 중 → 잠시 후 재시도
    raise HTTPException(409, "PVC_ALREADY_EXISTS")


def _validate_existing_volume(pvc: NotebookPvc | None) -> None:
    """EXISTING: WLM이 만든, 삭제 중이 아닌 PVC가 있어야 재사용할 수 있다"""
    if pvc is None:
        raise HTTPException(404, "PVC_NOT_FOUND")
    if pvc.is_terminating:
        raise HTTPException(409, "PVC_TERMINATING")
    if not pvc.is_created_by_wlm:
        raise HTTPException(403, "PVC_ACCESS_DENIED")
