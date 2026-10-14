from fastapi import HTTPException
from kubernetes.client.exceptions import ApiException
from sqlalchemy import select
from app.notebook.model import Notebook
from app.notebook.cluster import Cluster
import hashlib
from app.core.config import config


def list_volumes(db, workspace, user, cluster=None):
    owner_label = hashlib.sha256(user.owner.encode()).hexdigest()[:40]
    rows = db.scalars(select(Notebook).where(Notebook.namespace == workspace.namespace)).all()
    scope_rows = [r for r in rows if r.owner == user.owner and r.workspace_id == workspace.workspace_id
                  and r.spec.get("tenantId") == user.tenant_id]
    visible_names = {v["name"] for r in scope_rows for v in r.spec["volumes"]}
    foreign_names = {v["name"] for r in rows if r not in scope_rows for v in r.spec["volumes"]}
    assignments = {}
    kinds = {}
    for row in rows:
        for volume in row.spec["volumes"]:
            if row in scope_rows:
                kinds[volume["name"]] = volume["kind"]
            if row.state != "DELETED":
                assignments.setdefault(volume["name"], []).append(row.id)
    try:
        core = (cluster or Cluster()).core
        pvcs = core.list_namespaced_persistent_volume_claim(workspace.namespace,
            label_selector="wlm-owner=" + owner_label, _request_timeout=10).items
        pods = core.list_namespaced_pod(workspace.namespace, _request_timeout=10).items
        mounted = {v.persistent_volume_claim.claim_name for pod in pods for v in pod.spec.volumes or [] if v.persistent_volume_claim}
    except Exception:
        raise HTTPException(503, "PVC_LIST_UNAVAILABLE") from None
    result = []
    for pvc in pvcs:
        name = pvc.metadata.name
        if (pvc.metadata.labels or {}).get("wlm-owner") != owner_label:
            continue
        # Legacy labelled PVCs without history are visible only in the year-1 default scope.
        if name not in visible_names and (name in foreign_names or user.tenant_id is not None or workspace.workspace_id != config.NOTEBOOK_DEFAULT_WORKSPACE_ID):
            continue
        state = "Terminating" if pvc.metadata.deletion_timestamp else (pvc.status.phase or "Unknown")
        assigned = assignments.get(name, [])
        in_use = name in mounted
        reason = ("PVC_TERMINATING" if state == "Terminating" else "PVC_ALREADY_ASSIGNED" if assigned
                  else "PVC_IN_USE" if in_use else "PVC_NOT_BOUND" if state != "Bound" else None)
        result.append({"name": name, "namespace": workspace.namespace, "kind": kinds.get(name),
            "capacity": (pvc.status.capacity or {}).get("storage"),
            "requestedStorage": (pvc.spec.resources.requests or {}).get("storage"),
            "storageClass": pvc.spec.storage_class_name, "accessModes": pvc.spec.access_modes or [],
            "state": state, "assignedNotebookIds": [r.id for r in scope_rows if r.id in assigned],
            "inUse": in_use, "reusable": reason is None, "reasonCode": reason})
    return sorted(result, key=lambda v: v["name"])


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
            if (pvc.metadata.labels or {}).get("wlm-owner") != spec["ownerLabel"]:
                raise HTTPException(403, "PVC_ACCESS_DENIED")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(503, "PVC_VALIDATION_UNAVAILABLE") from None
