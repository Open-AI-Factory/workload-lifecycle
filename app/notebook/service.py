import logging
import threading
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select
from app.core.config import config
from app.core.db.session import session_factory
from app.notebook.client import NotebookClient
from app.notebook.cr import NotebookCR
from app.notebook.model import Notebook
from app.notebook.workspace import workspace_resolver
from app.notebook.repositories import check_repository, ensure_repository_free, lock_repository, managed_group_path
from app.gitlab.client import GitLabError, token_policy
from app.notebook.errors import NotebookOperationError
from app.notebook.resources import check_git_secret, delete_volumes, ensure_volumes
from app.notebook.enums import NotebookDesiredState, NotebookOperation, NotebookState, ResourceSource, VolumeKind

logger = logging.getLogger(__name__)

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
    # NEW: 이미 있으면 409 / EXISTING: 없음 404·보관 400·빈 저장소 409 (생성 요청 시점에 바로 응답)
    project = check_repository(git_request.source, git_request.projectName, group_path)
    git = git_request.model_dump(exclude_none=True)
    if project is not None:
        path = project["path_with_namespace"]   # GitLab의 실제 대소문자 경로
        git.update(projectId=project["id"], ref=project["default_branch"])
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
        ensure_repository_free(db, spec["git"]["projectPath"], spec["git"].get("projectId"))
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


def _needs_stop(cr: NotebookCR | None) -> bool:
    """CR이 있고 아직 중지 annotation이 없음"""
    return cr is not None and not cr.is_stopped


def reconcile(row, client):
    """DB의 목표 상태(desired_state)를 향해 Kubernetes 상태를 한 걸음 진행한다.
    한 번에 한 단계만 요청하고 return하며, 결과는 다음 주기(sync_once)에 다시 조회해서 확인한다."""
    cr = client.get_notebook_cr(row.namespace, row.id)   # NotebookCR 또는 None
    if row.desired_state == NotebookDesiredState.DELETED:
        _reconcile_delete(row, client, cr)
    elif row.desired_state == NotebookDesiredState.STOPPED:
        _reconcile_stop(row, client, cr)
    elif cr is None:
        _reconcile_create(row, client)
    else:
        _reconcile_running(row, client, cr)


def _reconcile_delete(row, client, cr: NotebookCR | None):
    """삭제: CR 정리 → Pod 종료 확인 → PVC 정리 → GitLab 토큰·Secret 정리 → DELETED"""
    pods = client.list_notebook_pods(row.namespace, row.id)
    if cr is not None:
        _remove_notebook_cr(row, client, cr, pods)
        return                                    # CR이 사라졌는지는 다음 주기에 확인
    if pods:
        if row.operation == NotebookOperation.FORCE_DELETING:
            client.force_delete_pods(row.namespace, [pod.metadata.name for pod in pods])
        return                                    # Pod 종료 대기
    if delete_volumes(row, client):
        return                                    # 삭제 요청한 PVC가 사라질 때까지 대기
    from app.notebook.gitlab import cleanup
    cleanup(row, client)
    row.state, row.operation = NotebookState.DELETED, NotebookOperation.NONE


def _remove_notebook_cr(row, client, cr: NotebookCR, pods):
    """Notebook CR 정리. 강제 삭제는 _force_remove_notebook_cr로 넘기고,
    일반 삭제는 중지 annotation → Pod 종료 대기 → CR 삭제 (딸린 StatefulSet·Service·VirtualService도 함께 삭제됨)"""
    ns, name = row.namespace, row.id
    if row.operation == NotebookOperation.FORCE_DELETING:
        _force_remove_notebook_cr(client, ns, name, cr, pods)
        return
    if cr.is_deleting:
        return                                    # 이미 삭제 진행 중
    if not cr.is_stopped:
        client.set_stop_annotation(ns, name)       # Notebook 중지 → Pod 정상 종료 시작 (notebook-controller가 replicas=0)
    if pods:
        return                                    # Pod 종료 대기
    client.delete_notebook_cr(ns, name)


def _force_remove_notebook_cr(client, ns, name, cr: NotebookCR, pods):
    """Notebook CR 정리 (강제): Pod는 매번 유예시간 0으로 삭제하고, CR은 아직 삭제 요청 전일 때만 삭제.
    일반 삭제가 멈춘 경우(CR 삭제 중 + Pod Terminating)에도 Pod를 계속 정리한다. PVC 보호 finalizer는 건드리지 않는다"""
    client.force_delete_pods(ns, [pod.metadata.name for pod in pods])
    if not cr.is_deleting:
        client.delete_notebook_cr(ns, name)


def _reconcile_stop(row, client, cr: NotebookCR | None):
    """중지: 중지 annotation → Pod 종료 확인 → STOPPED (CR·PVC는 유지)"""
    if _needs_stop(cr):
        client.set_stop_annotation(row.namespace, row.id)   # Notebook 중지 → Pod 정상 종료 시작
    if client.list_notebook_pods(row.namespace, row.id):
        return                                    # Pod 종료 대기
    row.state, row.operation = NotebookState.STOPPED, NotebookOperation.NONE


def _reconcile_create(row, client):
    """생성: GitLab 연결 → Git Secret 확인 → PVC 준비 → Notebook CR 생성"""
    if row.operation == NotebookOperation.NONE:
        # 정상 실행 중이던 Notebook의 CR이 사라짐 (Kubeflow 화면 등에서 직접 삭제)
        row.state, row.operation, row.error = NotebookState.FAILED, NotebookOperation.FAILED, "NOTEBOOK_RESOURCE_MISSING"
        return
    from app.notebook.gitlab import provision
    provision(row, client)                        # GitLab 저장소·브랜치 보호·토큰·Secret
    check_git_secret(row, client)
    ensure_volumes(row, client)
    client.create_notebook_cr(row.namespace, row.id, row.spec, config.NOTEBOOK_GIT_IMAGE)


def _reconcile_running(row, client, cr: NotebookCR):
    """실행·감시: (재시작이면 중지 annotation 제거) → Pod 상태·접속 경로를 관찰해 기록"""
    ns, name = row.namespace, row.id
    if cr.is_stopped:
        if client.list_notebook_pods(ns, name):
            row.state = NotebookState.PENDING              # 이전 Pod 종료 대기
            return
        client.clear_stop_annotation(ns, name)     # Notebook 재시작 → 같은 PVC로 Pod 재기동
    pods = client.list_notebook_pods(ns, name)
    row.conditions = [{"type": c.type, "status": str(c.status).upper(),
                       "reason": c.reason, "message": c.message,
                       "lastTransitionTime": c.last_transition_time.isoformat() if c.last_transition_time else None}
                      for pod in pods for c in pod.status.conditions or []]
    ready = any(not pod.metadata.deletion_timestamp and any(c.type == "Ready" and c.status == "True" for c in pod.status.conditions or []) for pod in pods)
    row.state = NotebookState.RUNNING if ready else NotebookState.PENDING
    if ready:
        row.operation, row.error = NotebookOperation.NONE, None
    row.spec = {**row.spec, "accessRoutingReady": client.is_route_ready(ns, name) if ready else False}


def sync_once(client):
    with session_factory() as db:
        # Transaction lock allows multiple web workers without duplicate reconcilers.
        from sqlalchemy import text
        if not db.scalar(text("SELECT pg_try_advisory_xact_lock(72010908)")):
            return
        rows = db.scalars(select(Notebook).where(Notebook.state != NotebookState.DELETED, Notebook.operation.not_in([NotebookOperation.FAILED, NotebookOperation.DELETE_FAILED])).with_for_update(skip_locked=True)).all()
        for row in rows:
            try:
                reconcile(row, client)
                if row.operation != NotebookOperation.NONE and (datetime.now(timezone.utc) - row.operation_started_at).total_seconds() > config.NOTEBOOK_OPERATION_TIMEOUT:
                    row.operation = NotebookOperation.DELETE_FAILED if row.desired_state == NotebookDesiredState.DELETED else NotebookOperation.FAILED
                    row.error = "OPERATION_TIMEOUT"
            except (GitLabError, NotebookOperationError) as error:
                # 원인 코드를 그대로 reasonCode로 남긴다 (예: GITLAB_PROJECT_CREATE_FAILED, PVC_IN_USE)
                row.operation = NotebookOperation.DELETE_FAILED if row.desired_state == NotebookDesiredState.DELETED else NotebookOperation.FAILED
                row.error = error.code
                logger.warning("Notebook operation failed: %s %s", row.id, error.code)
            except Exception:
                # Do not persist upstream exception bodies containing credentials or manifests.
                row.operation = NotebookOperation.DELETE_FAILED if row.desired_state == NotebookDesiredState.DELETED else NotebookOperation.FAILED
                row.error = "CLUSTER_OPERATION_FAILED"
                logger.warning("Notebook cluster operation failed: %s", row.id)
        db.commit()


def worker(stop: threading.Event):
    # kubernetes python client는 동기(blocking) API라 별도 스레드에서 주기적으로 실행한다.
    client = None
    while not stop.is_set():
        try:
            if client is None:
                client = NotebookClient()
            sync_once(client)
        except Exception:
            logger.warning("Notebook reconciliation unavailable")
            client = None
        # sleep 대신 wait: 종료 요청(stop.set()) 시 즉시 깨어나 루프를 빠져나간다.
        stop.wait(max(1, config.NOTEBOOK_SYNC_SECONDS))


def start_worker():
    stop = threading.Event()
    thread = threading.Thread(target=worker, args=(stop,), name="notebook-reconciler", daemon=True)
    thread.start()
    return stop, thread
