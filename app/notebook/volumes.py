from fastapi import HTTPException
from kubernetes.client.exceptions import ApiException
from sqlalchemy import select
from app.notebook.model import Notebook
from app.notebook.cluster import Cluster
from app.core.config import config


def list_volumes(db, workspace, cluster=None):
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
    pvc_kind = {}             # 원본 kinds         : {PVC이름: "WORKSPACE" 또는 "DATA"}
    pvc_assigned_to = {}      # 원본 assignments   : {PVC이름: [이 PVC를 쓰는, 삭제 안 된 Notebook ID들]}

    for row in rows:
        for volume in row.spec["volumes"]:      # Notebook 하나에 PVC가 여러 개(코드용/데이터용)
            name = volume["name"]
            if row in my_rows:
                my_pvc_names.add(name)
                pvc_kind[name] = volume["kind"]
            else:
                other_pvc_names.add(name)
            if row.state != "DELETED":           # 삭제된 Notebook은 PVC를 점유하지 않은 것으로 봄
                if name not in pvc_assigned_to:
                    pvc_assigned_to[name] = []
                pvc_assigned_to[name].append(row.id)   # 워크스페이스 구분 없이 전부 기록

    # ───────── 2단계: Kubernetes ─────────
    try:
        core = (cluster or Cluster()).core   # 테스트에서는 가짜 cluster를 넘기고, 운영에서는 진짜를 씀
        # kubectl get pvc -n <ns> -l wlm-notebook  (WLM이 만든 PVC만)
        pvcs = core.list_namespaced_persistent_volume_claim(
            workspace.namespace, label_selector="wlm-notebook", _request_timeout=10).items
        # kubectl get pod -n <ns>
        pods = core.list_namespaced_pod(workspace.namespace, _request_timeout=10).items

        # 지금 Pod가 실제로 마운트하고 있는 PVC 이름들
        mounted = set()
        for pod in pods:
            for v in (pod.spec.volumes or []):          # 볼륨이 없는 Pod도 있으니 None 방어
                if v.persistent_volume_claim:            # PVC 타입 볼륨만 (configMap, emptyDir 등은 제외)
                    mounted.add(v.persistent_volume_claim.claim_name)
    except Exception:
        raise HTTPException(503, "PVC_LIST_UNAVAILABLE") from None

    # ───────── 3단계: 합쳐서 판정 ─────────
    result = []
    for pvc in pvcs:
        name = pvc.metadata.name

        # (a) 라벨 재확인: label_selector로 이미 걸렀지만 한 번 더 확인하는 안전장치
        labels = pvc.metadata.labels or {}
        if not labels.get("wlm-notebook"):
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


def validate_volumes(db, namespace, spec, cluster=None):
    """Read-only preflight, shared by preview and locked creation."""
    names = {v["name"] for v in spec["volumes"]}
    rows = db.scalars(select(Notebook).where(Notebook.namespace == namespace, Notebook.state != "DELETED")).all()
    if any(names.intersection(v["name"] for v in row.spec["volumes"]) for row in rows):
        raise HTTPException(409, "PVC_ALREADY_ASSIGNED")
    try:
        core = (cluster or Cluster()).core
        pods = core.list_namespaced_pod(namespace, _request_timeout=10).items
        if any(v.persistent_volume_claim and v.persistent_volume_claim.claim_name in names
               for pod in pods for v in pod.spec.volumes or []):
            raise HTTPException(409, "PVC_IN_USE")
        for volume in spec["volumes"]:
            try:
                pvc = core.read_namespaced_persistent_volume_claim(volume["name"], namespace, _request_timeout=10)
            except ApiException as error:
                if error.status != 404:
                    raise
                if volume["source"] == "EXISTING":
                    raise HTTPException(404, "PVC_NOT_FOUND") from None
                continue
            if pvc.metadata.deletion_timestamp:
                raise HTTPException(409, "PVC_TERMINATING")
            if volume["source"] == "NEW":
                raise HTTPException(409, "PVC_ALREADY_EXISTS")
            # EXISTING은 WLM이 만든(wlm-notebook 라벨) PVC만 재사용 가능
            if not (pvc.metadata.labels or {}).get("wlm-notebook"):
                raise HTTPException(403, "PVC_ACCESS_DENIED")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(503, "PVC_VALIDATION_UNAVAILABLE") from None
