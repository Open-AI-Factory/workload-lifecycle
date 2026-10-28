"""Notebook API 처리 (HTTP 요청 스레드에서 실행).

요청을 검증하고 DB에 목표 상태(desired_state)·작업(operation)을 기록한 뒤 바로 응답한다.
실제 Kubernetes·GitLab 처리는 worker.py의 백그라운드 스레드가 reconcile.py로 진행한다.
"""
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select
from app.core.config import config
from app.core.db.session import session_factory
from app.notebook.model import Notebook
from app.notebook.workspace import workspace_resolver
from app.notebook.repositories import find_repository, validate_repository, validate_repository_free, lock_repository, managed_group_path
from app.gitlab.client import GitLabError, token_policy
from app.notebook.enums import NotebookDesiredState, NotebookOperation, NotebookState, ResourceSource, VolumeKind

# Workspace 볼륨 안의 clone 디렉터리 (요청으로 받지 않고 고정)
GIT_DIRECTORY = "project"


def read(row):
    from app.notebook.access import access_info
    spec = row.spec
    return {"notebookId": row.id, "displayName": spec["displayName"],
            "workspaceId": row.workspace_id, "k8sNamespace": row.namespace,
            "description": spec.get("description"), "ide": spec["ide"], "image": spec["image"],
            "createdAt": row.created_at, "state": row.state,
            "desiredState": row.desired_state, "operationStatus": row.operation,
            "resources": spec["resources"], "volumes": spec["volumes"],
            "conditions": row.conditions, "reasonCode": row.error,
            "gitUrl": (spec.get("git") or {}).get("repositoryUrl"),
            "gitRef": (spec.get("git") or {}).get("ref"),
            "git": {k: v for k, v in (spec.get("git") or {}).items() if k in {"source", "projectName", "repositoryUrl", "ref", "directory", "projectId", "projectPath", "pushEnabled"}},
            "installLog": [], "access": access_info(row), "gitAuthor": spec.get("gitAuthor")}


def get_notebook(db, name):
    row = db.get(Notebook, name)
    if not row or row.state == NotebookState.DELETED:
        raise HTTPException(404, "NOTEBOOK_NOT_FOUND")
    return row


def prepare(request, catalog=None, *, validate_git=True):
    workspace = workspace_resolver.resolve(request.workspaceId)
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
        if v.kind == VolumeKind.WORKSPACE and v.accessMode == "ReadOnlyMany":
            raise HTTPException(400, "WORKSPACE_MUST_BE_WRITABLE")
    if not validate_git:
        spec = request.model_dump(exclude_none=True, exclude={"git"})
        spec["workspaceId"] = workspace.workspace_id
        return "nb-" + uuid4().hex[:20], spec, workspace
    git_request = request.git
    if not config.NOTEBOOK_GIT_IMAGE:
        raise HTTPException(400, "GIT_CONFIGURATION_INVALID")
    group_path = managed_group_path()
    try:
        level, days = token_policy()
    except GitLabError:
        raise HTTPException(503, "GITLAB_TOKEN_POLICY_NOT_CONFIGURED") from None
    project = find_repository(f"{group_path}/{git_request.projectName}")
    # NEW: 이미 있으면 409 / EXISTING: 없음 404·보관 400·빈 저장소 409 (생성 요청 시점에 바로 응답)
    validate_repository(git_request.source, project)
    git = git_request.model_dump(exclude_none=True)
    if project is not None:
        path = project.full_path   # GitLab의 실제 대소문자 경로
        git.update(projectId=project.id, ref=project.default_branch)
    else:
        path = f"{group_path}/{git_request.projectName}"   # ref 생략 시 provision에서 기본 브랜치로 채움
    new = git_request.source == ResourceSource.NEW
    spec = request.model_dump(exclude_none=True, exclude={"git"})
    spec["workspaceId"] = workspace.workspace_id
    name = "nb-" + uuid4().hex[:20]
    git.update(projectName=path.rsplit("/", 1)[-1], projectPath=path, directory=GIT_DIRECTORY,
               repositoryUrl=config.GITLAB_URL.rstrip("/") + "/" + path + ".git",
               credentialSecret=name + "-git", pushEnabled=True,
               # 내부 처리용: provision에서 NEW만 저장소(필요 시 default 그룹) 생성
               groupPath=group_path, createIfMissing=new, createGroupIfMissing=new and group_path == "default",
               tokenAccessLevel=level, tokenTtlDays=days)
    spec["git"] = git
    from app.notebook.identity import git_author
    spec["gitAuthor"] = git_author()
    return name, spec, workspace


def create(request):
    name, spec, workspace = prepare(request)
    with session_factory() as db:
        # Prevent concurrent API creates from claiming the same volume via a namespace lock.
        from sqlalchemy import text
        db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:ns))"), {"ns": workspace.namespace})
        # 저장소 1개 : Notebook 1개 (같은 저장소 동시 생성은 잠금으로 직렬화)
        lock_repository(db, spec["git"]["projectPath"])
        validate_repository_free(db, spec["git"]["projectPath"], spec["git"].get("projectId"))
        from app.notebook.volumes import validate_volumes
        validate_volumes(db, workspace.namespace, spec)
        row = Notebook(id=name, namespace=workspace.namespace, workspace_id=workspace.workspace_id, spec=spec, state=NotebookState.PENDING,
                       desired_state=NotebookDesiredState.RUNNING, operation=NotebookOperation.CREATING, policies={}, conditions=[])
        db.add(row)
        db.commit()
        db.refresh(row)
        return read(row)


def action(name, desired, policies=None, force=False):
    with session_factory() as db:
        db.execute(select(Notebook).where(Notebook.id == name).with_for_update())
        row = get_notebook(db, name)
        if force and row.operation != NotebookOperation.DELETE_FAILED:
            raise HTTPException(409, "FORCE_REQUIRES_DELETE_FAILURE")
        if desired == NotebookDesiredState.DELETED and row.operation in {NotebookOperation.DELETING, NotebookOperation.FORCE_DELETING}:
            raise HTTPException(409, "NOTEBOOK_DELETION_IN_PROGRESS")
        if row.operation in {NotebookOperation.DELETING, NotebookOperation.FORCE_DELETING, NotebookOperation.DELETE_FAILED} and desired != NotebookDesiredState.DELETED:
            raise HTTPException(409, "NOTEBOOK_DELETION_IN_PROGRESS")
        if desired == NotebookDesiredState.DELETED:
            if policies is not None:
                if set(policies) - {v["name"] for v in row.spec["volumes"]}:
                    raise HTTPException(400, "UNKNOWN_VOLUME")
                row.policies = policies
            row.operation = NotebookOperation.FORCE_DELETING if force else NotebookOperation.DELETING
        else:
            if row.operation not in {NotebookOperation.NONE, NotebookOperation.FAILED}:
                raise HTTPException(409, "NOTEBOOK_OPERATION_IN_PROGRESS")
            row.operation = NotebookOperation.STARTING if desired == NotebookDesiredState.RUNNING else NotebookOperation.STOPPING
        row.desired_state = desired
        row.operation_started_at = datetime.now(timezone.utc)
        row.error = None
        db.commit()
        return read(row)
