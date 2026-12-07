"""Notebook 하나의 상태 맞추기 (백그라운드 스레드에서 worker.sync_once가 호출).

DB의 목표 상태(desired_state)를 향해 Kubernetes 상태를 한 걸음씩 진행한다.
한 번에 한 단계만 요청하고 return하며, 결과는 다음 주기에 다시 조회해서 확인한다.
"""
from app.core.config import config
from app.notebook.k8s.client import NotebookClient
from app.notebook.k8s.cr import NotebookCR
from app.notebook.enums import NotebookDesiredState, NotebookOperation, NotebookState
from app.notebook.gitlab.provisioner import cleanup, provision, validate_git_secret
from app.notebook.notebook.model import Notebook
from app.notebook.k8s.pods import NotebookPods
from app.notebook.volume.provisioner import delete_volumes, ensure_volumes, validate_volumes_not_mounted


def reconcile(row: Notebook, client: NotebookClient):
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


def _reconcile_delete(row: Notebook, client: NotebookClient, cr: NotebookCR | None):
    """삭제: CR 정리 → Pod 종료 확인 → PVC 정리 → GitLab 토큰·Secret 정리 → DELETED"""
    pods = client.list_notebook_pods(row.namespace, row.id)
    if cr is not None:
        _remove_notebook_cr(row, client, cr, pods)
        return                                    # CR이 사라졌는지는 다음 주기에 확인
    if pods:
        if row.operation == NotebookOperation.FORCE_DELETING:
            client.force_delete_pods(row.namespace, pods.names)
        return                                    # Pod 종료 대기
    if delete_volumes(row, client):
        return                                    # 삭제 요청한 PVC가 사라질 때까지 대기
    cleanup(row, client)
    row.state, row.operation = NotebookState.DELETED, NotebookOperation.NONE


def _remove_notebook_cr(row: Notebook, client: NotebookClient, cr: NotebookCR, pods: NotebookPods):
    """Notebook CR 정리. 강제 삭제는 _force_remove_notebook_cr로 넘기고,
    일반 삭제는 중지 annotation → Pod 종료 대기 → CR 삭제 (딸린 StatefulSet·Service·VirtualService도 함께 삭제됨)"""
    ns, name = row.namespace, row.id
    if row.operation == NotebookOperation.FORCE_DELETING:
        _force_remove_notebook_cr(row, client, cr, pods)
        return
    if cr.is_deleting:
        return                                    # 이미 삭제 진행 중
    if not cr.is_stopped:
        client.set_stop_annotation(ns, name)      # Notebook 중지 → Pod 정상 종료 시작 (notebook-controller가 replicas=0)
    if pods:
        return                                    # Pod 종료 대기
    client.delete_notebook_cr(ns, name)


def _force_remove_notebook_cr(row: Notebook, client: NotebookClient, cr: NotebookCR, pods: NotebookPods):
    """Notebook CR 정리 (강제): Pod는 매번 유예시간 0으로 삭제하고, CR은 아직 삭제 요청 전일 때만 삭제.
    일반 삭제가 멈춘 경우(CR 삭제 중 + Pod Terminating)에도 Pod를 계속 정리한다. PVC 보호 finalizer는 건드리지 않는다"""
    client.force_delete_pods(row.namespace, pods.names)
    if not cr.is_deleting:
        client.delete_notebook_cr(row.namespace, row.id)


def _reconcile_stop(row: Notebook, client: NotebookClient, cr: NotebookCR | None):
    """중지: 중지 annotation → Pod 종료 확인 → STOPPED (CR·PVC는 유지)"""
    if _needs_stop(cr):
        client.set_stop_annotation(row.namespace, row.id)   # Notebook 중지 → Pod 정상 종료 시작
    if client.exists_notebook_pods(row.namespace, row.id):
        return                                    # Pod 종료 대기
    row.state, row.operation = NotebookState.STOPPED, NotebookOperation.NONE


def _reconcile_create(row: Notebook, client: NotebookClient):
    """생성: GitLab 연결 → Git Secret 확인 → PVC 준비 → Notebook CR 생성"""
    if _expects_existing_cr(row):
        # CR이 있어야 하는데 사라짐 (Kubeflow 화면 등에서 직접 삭제)
        row.state, row.operation, row.error = NotebookState.FAILED, NotebookOperation.FAILED, "NOTEBOOK_RESOURCE_MISSING"
        return
    provision(row, client)                        # GitLab 저장소·브랜치 보호·토큰·Secret
    validate_git_secret(row, client)
    ensure_volumes(row, client)
    client.create_notebook_cr(row.namespace, row.id, row.notebook_spec, config.NOTEBOOK_GIT_IMAGE)


def _reconcile_running(row: Notebook, client: NotebookClient, cr: NotebookCR):
    """실행·감시: (재시작이면 PVC 사용 확인 후 중지 annotation 제거) → Pod 상태·접속 경로를 관찰해 기록"""
    ns, name = row.namespace, row.id
    if cr.is_stopped:
        if client.exists_notebook_pods(ns, name):
            row.state = NotebookState.PENDING     # 이전 Pod 종료 대기
            return
        validate_volumes_not_mounted(row, client)   # 중지된 동안 다른 Pod가 PVC를 마운트했으면 PVC_IN_USE
        client.clear_stop_annotation(ns, name)    # Notebook 재시작 → 같은 PVC로 Pod 재기동
    pods = client.list_notebook_pods(ns, name)
    row.conditions = pods.conditions
    ready = pods.any_ready
    row.state = NotebookState.RUNNING if ready else NotebookState.PENDING
    if ready:
        row.operation, row.error = NotebookOperation.NONE, None
    routed = client.is_route_ready(ns, name) if ready else False
    row.spec = row.notebook_spec.with_access_routing_ready(routed).raw


def _needs_stop(cr: NotebookCR | None) -> bool:
    """CR이 있고 아직 중지 annotation이 없음"""
    return cr is not None and not cr.is_stopped


def _expects_existing_cr(row: Notebook) -> bool:
    """생성·시작 작업이 이미 끝나(operation=NONE) CR이 있어야 하는 상태인지.
    이때 CR이 없으면 생성 중이 아니라 밖에서 지워진 것"""
    return row.operation == NotebookOperation.NONE
