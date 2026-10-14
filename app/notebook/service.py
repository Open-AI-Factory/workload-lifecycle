import asyncio
import hashlib
import logging
import re
from datetime import datetime, timezone
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select
from app.core.config import config
from app.core.db.session import session_factory
from app.notebook.cluster import Cluster
from app.notebook.model import Notebook
from app.notebook.workspace import workspace_resolver
from app.notebook.schema import Git
from app.gitlab.client import GitLabError, token_policy

logger = logging.getLogger(__name__)


def read(row, user=None):
    from app.notebook.access import access_info
    spec = row.spec
    return {"notebookId": row.id, "displayName": spec["displayName"],
            "workspaceId": row.workspace_id, "k8sNamespace": row.namespace,
            "description": spec.get("description"), "ide": spec["ide"], "image": spec["image"],
            "creator": row.owner, "createdAt": row.created_at, "state": row.state,
            "desiredState": row.desired_state, "operationStatus": row.operation,
            "resources": spec["resources"], "volumes": spec["volumes"],
            "conditions": row.conditions, "reasonCode": row.error,
            "gitUrl": (spec.get("git") or {}).get("repositoryUrl"),
            "gitRef": (spec.get("git") or {}).get("ref"),
            "git": {k: v for k, v in (spec.get("git") or {}).items() if k in {"repositoryUrl", "ref", "directory", "projectId", "projectPath", "pushEnabled"}},
            "installLog": [], "access": access_info(row, user), "gitAuthor": spec.get("gitAuthor")}


def owned(db, name, user):
    row = db.get(Notebook, name)
    if not row or row.state == "DELETED":
        raise HTTPException(404, "NOTEBOOK_NOT_FOUND")
    workspace_resolver.authorize(row.workspace_id, user)
    if (getattr(row, "spec", {}) or {}).get("tenantId") != user.tenant_id:
        raise HTTPException(403, "NOTEBOOK_TENANT_ACCESS_DENIED")
    if row.owner != user.owner and "notebook:manage" not in user.permissions:
        raise HTTPException(403, "NOTEBOOK_ACCESS_DENIED")
    return row


def prepare(request, user, catalog=None, *, validate_git=True):
    user.require("notebook:create")
    workspace = workspace_resolver.resolve(request.workspaceId, user)
    from app.notebook.catalog import images
    registered = images() if catalog is None else catalog
    if not any(i["value"] == request.image and i["ide"] == request.ide for i in registered):
        raise HTTPException(400, "NOTEBOOK_CONFIGURATION_INVALID")
    r = request.resources
    if max(r.cpu, r.cpuLimit or r.cpu) > config.NOTEBOOK_MAX_CPU or max(r.memoryGi, r.memoryLimitGi or r.memoryGi) > config.NOTEBOOK_MAX_MEMORY_GI or r.gpu > config.NOTEBOOK_MAX_GPU:
        raise HTTPException(400, "RESOURCE_LIMIT_EXCEEDED")
    for v in request.volumes:
        if v.storageClass and v.storageClass not in config.NOTEBOOK_STORAGE_CLASSES:
            raise HTTPException(400, "STORAGE_CLASS_NOT_ALLOWED")
        if v.kind == "WORKSPACE" and v.accessMode == "ReadOnlyMany":
            raise HTTPException(400, "WORKSPACE_MUST_BE_WRITABLE")
    if not validate_git:
        spec = request.model_dump(exclude_none=True, exclude={"git"})
        spec.update(workspaceId=workspace.workspace_id, tenantId=user.tenant_id,
                    ownerLabel=hashlib.sha256(user.owner.encode()).hexdigest()[:40])
        return "nb-" + uuid4().hex[:20], spec, workspace
    git_request = request.git
    if git_request is None and config.NOTEBOOK_GITLAB_AUTO_LINK:
        # Preserve explicit projectName paths; names outside the Git slug contract
        # get a deterministic hash so Unicode/truncation cannot collide.
        project_name = request.displayName if re.fullmatch(r"[a-z0-9][a-z0-9-]{0,40}", request.displayName) else "notebook-" + hashlib.sha256(request.displayName.encode()).hexdigest()[:20]
        git_request = Git(projectName=project_name, createIfMissing=True)
    group_path = None
    if git_request:
        if not config.NOTEBOOK_GIT_IMAGE:
            raise HTTPException(400, "GIT_CONFIGURATION_INVALID")
        if git_request.projectName:
            if user.tenant_id is not None:
                group_path = config.GITLAB_TENANT_GROUP_PATHS.get(user.tenant_id)
                if not group_path:
                    raise HTTPException(503, "GITLAB_TENANT_MAPPING_NOT_CONFIGURED")
            else:
                group_path = config.GITLAB_NAMESPACE_PATH
            if not group_path or not re.fullmatch(r"[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*", group_path):
                raise HTTPException(503, "GITLAB_NAMESPACE_NOT_CONFIGURED")
            try:
                level, days = token_policy()
            except GitLabError:
                raise HTTPException(503, "GITLAB_TOKEN_POLICY_NOT_CONFIGURED") from None
            if git_request.createIfMissing:
                user.require("notebook:git-create")
        elif urlsplit(git_request.repositoryUrl).hostname not in config.NOTEBOOK_GIT_HOSTS:
            raise HTTPException(400, "GIT_HOST_NOT_ALLOWED")
        elif git_request.credentialSecret:
            # Credential provisioning is operator-managed, never arbitrary secret access.
            user.require("notebook:git-configure")
    spec = request.model_dump(exclude_none=True)
    spec["workspaceId"] = workspace.workspace_id
    spec["tenantId"] = user.tenant_id
    spec["ownerLabel"] = hashlib.sha256(user.owner.encode()).hexdigest()[:40]
    name = "nb-" + uuid4().hex[:20]
    if git_request and git_request.projectName:
        path = f"{group_path}/{git_request.projectName}"
        spec["git"] = git_request.model_dump(exclude_none=True)
        spec["git"].update(projectPath=path,
                           repositoryUrl=config.GITLAB_URL.rstrip("/") + "/" + path + ".git",
                           credentialSecret=name + "-git", pushEnabled=True,
                           groupPath=group_path, createGroupIfMissing=user.tenant_id is None and group_path == "default",
                           tenantId=user.tenant_id, tokenAccessLevel=level, tokenTtlDays=days)
    if git_request:
        from app.notebook.identity import git_author
        spec["gitAuthor"] = git_author(user)
    return name, spec, workspace


def create(request, user):
    name, spec, workspace = prepare(request, user)
    with session_factory() as db:
        # Prevent concurrent API creates from claiming the same volume via a namespace lock.
        from sqlalchemy import text
        db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:ns))"), {"ns": workspace.namespace})
        from app.notebook.volumes import validate_volumes
        validate_volumes(db, workspace.namespace, spec)
        row = Notebook(id=name, owner=user.owner,
                       namespace=workspace.namespace, workspace_id=workspace.workspace_id, spec=spec, state="PENDING",
                       desired_state="RUNNING", operation="CREATING", policies={}, conditions=[])
        db.add(row)
        db.commit()
        db.refresh(row)
        return read(row)


def action(name, user, desired, policies=None, force=False):
    user.require("notebook:force-delete" if force else {"RUNNING": "notebook:start", "STOPPED": "notebook:stop", "DELETED": "notebook:delete"}[desired])
    with session_factory() as db:
        db.execute(select(Notebook).where(Notebook.id == name).with_for_update())
        row = owned(db, name, user)
        if force and row.operation != "DELETE_FAILED":
            raise HTTPException(409, "FORCE_REQUIRES_DELETE_FAILURE")
        if desired == "DELETED" and row.operation in {"DELETING", "FORCE_DELETING"}:
            raise HTTPException(409, "NOTEBOOK_DELETION_IN_PROGRESS")
        if row.operation in {"DELETING", "FORCE_DELETING", "DELETE_FAILED"} and desired != "DELETED":
            raise HTTPException(409, "NOTEBOOK_DELETION_IN_PROGRESS")
        if desired == "DELETED":
            if policies is not None:
                if set(policies) - {v["name"] for v in row.spec["volumes"]}:
                    raise HTTPException(400, "UNKNOWN_VOLUME")
                if "DELETE" in policies.values():
                    user.require("notebook:volume-delete")
                row.policies = policies
            row.operation = "FORCE_DELETING" if force else "DELETING"
        else:
            if row.operation not in {"NONE", "FAILED"}:
                raise HTTPException(409, "NOTEBOOK_OPERATION_IN_PROGRESS")
            row.operation = "STARTING" if desired == "RUNNING" else "STOPPING"
        row.desired_state = desired
        row.operation_started_at = datetime.now(timezone.utc)
        row.error = None
        db.commit()
        return read(row)


def reconcile(row, cluster):
    spec = row.spec
    ns, name = row.namespace, row.id
    cr = cluster.get(ns, name)
    if row.desired_state == "DELETED":
        if cr:
            cluster.stop(ns, name)
        pods = cluster.pods(ns, name)
        if row.operation == "FORCE_DELETING":
            cluster.delete(ns, name)
            # Force only shortens pod grace period. Storage finalizers remain intact.
            from kubernetes import client
            for pod in pods:
                cluster.core.delete_namespaced_pod(pod.metadata.name, ns, body=client.V1DeleteOptions(grace_period_seconds=0))
        if pods:
            return
        if cr:
            cluster.delete(ns, name)
            return
        done = True
        for v in spec["volumes"]:
            if row.policies.get(v["name"], "RETAIN") == "DELETE":
                done = cluster.delete_pvc(ns, v["name"], spec["ownerLabel"]) and done
        if done:
            from app.notebook.gitlab import cleanup
            cleanup(row, cluster)
            row.state, row.operation = "DELETED", "NONE"
        return
    if row.desired_state == "STOPPED":
        if cr:
            cluster.stop(ns, name)
        if not cluster.pods(ns, name):
            row.state, row.operation = "STOPPED", "NONE"
        return
    if not cr:
        if row.operation == "NONE":
            row.state, row.operation, row.error = "FAILED", "FAILED", "NOTEBOOK_RESOURCE_MISSING"
            return
        from app.notebook.gitlab import provision
        provision(row, cluster)
        cluster.create(ns, name, row.spec, config.NOTEBOOK_GIT_IMAGE)
        return
    from app.notebook.cluster import STOP
    if STOP in cr.get("metadata", {}).get("annotations", {}):
        if cluster.pods(ns, name):
            row.state = "PENDING"
            return
        cluster.stop(ns, name, False)
    pods = cluster.pods(ns, name)
    row.conditions = [{"type": c.type, "status": str(c.status).upper(),
                       "reason": c.reason, "message": c.message,
                       "lastTransitionTime": c.last_transition_time.isoformat() if c.last_transition_time else None}
                      for pod in pods for c in pod.status.conditions or []]
    ready = any(not pod.metadata.deletion_timestamp and any(c.type == "Ready" and c.status == "True" for c in pod.status.conditions or []) for pod in pods)
    row.state = "RUNNING" if ready else "PENDING"
    if ready:
        row.operation, row.error = "NONE", None
    row.spec = {**row.spec, "accessRoutingReady": cluster.route_ready(ns, name) if ready else False}


def sync_once(cluster):
    with session_factory() as db:
        # Transaction lock allows multiple web workers without duplicate reconcilers.
        from sqlalchemy import text
        if not db.scalar(text("SELECT pg_try_advisory_xact_lock(72010908)")):
            return
        rows = db.scalars(select(Notebook).where(Notebook.state != "DELETED", Notebook.operation.not_in(["FAILED", "DELETE_FAILED"])).with_for_update(skip_locked=True)).all()
        for row in rows:
            try:
                reconcile(row, cluster)
                if row.operation != "NONE" and (datetime.now(timezone.utc) - row.operation_started_at).total_seconds() > config.NOTEBOOK_OPERATION_TIMEOUT:
                    row.operation = "DELETE_FAILED" if row.desired_state == "DELETED" else "FAILED"
                    row.error = "OPERATION_TIMEOUT"
            except GitLabError as error:
                row.operation = "DELETE_FAILED" if row.desired_state == "DELETED" else "FAILED"
                row.error = error.code
                logger.warning("Notebook GitLab operation failed: %s", row.id)
            except Exception:
                # Do not persist upstream exception bodies containing credentials or manifests.
                row.operation = "DELETE_FAILED" if row.desired_state == "DELETED" else "FAILED"
                row.error = "CLUSTER_OPERATION_FAILED"
                logger.warning("Notebook cluster operation failed: %s", row.id)
        db.commit()


async def worker():
    cluster = None
    while True:
        try:
            if cluster is None:
                cluster = await asyncio.to_thread(Cluster)
            await asyncio.to_thread(sync_once, cluster)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("Notebook reconciliation unavailable")
            cluster = None
        await asyncio.sleep(max(1, config.NOTEBOOK_SYNC_SECONDS))
