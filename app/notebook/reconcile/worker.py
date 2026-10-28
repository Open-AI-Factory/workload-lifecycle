"""Notebook 백그라운드 동기화 스레드.

앱 시작 시 start_worker()로 띄우고, NOTEBOOK_SYNC_SECONDS마다 sync_once()가
처리 대상 Notebook을 reconciler.py로 한 걸음씩 진행한 뒤 결과(상태·오류 코드)를 DB에 저장한다.
"""
import logging
import threading

from sqlalchemy import select, text
from app.core.config import config
from app.core.db.session import session_factory
from app.gitlab.client import GitLabError
from app.notebook.k8s.client import NotebookClient
from app.notebook.enums import NotebookOperation, NotebookState
from app.notebook.exception import NotebookOperationError
from app.notebook.model import Notebook
from app.notebook.reconcile.reconciler import reconcile

logger = logging.getLogger(__name__)

# Postgres advisory lock 키. WLM Pod가 여러 개 떠 있어도 동기화는 한 곳에서만 실행되게 한다
_RECONCILER_LOCK_KEY = 72010908


def start_worker() -> tuple[threading.Event, threading.Thread]:
    """동기화 스레드를 띄우고 (종료 신호, 스레드)를 돌려준다. 앱 종료 시 신호를 set()하고 join()한다"""
    stop = threading.Event()
    thread = threading.Thread(target=worker, args=(stop,), name="notebook-reconciler", daemon=True)
    thread.start()
    return stop, thread


def worker(stop: threading.Event):
    """종료 신호가 올 때까지 NOTEBOOK_SYNC_SECONDS마다 sync_once를 실행한다.
    kubernetes python client는 동기(blocking) API라 별도 스레드에서 돌린다. 실패해도 루프는 계속되고
    다음 주기에 클라이언트를 새로 만든다"""
    client = None
    while not stop.is_set():
        try:
            if client is None:
                client = NotebookClient()
            sync_once(client)
        except Exception:
            logger.warning("Notebook reconciliation unavailable")
            client = None
        stop.wait(max(1, config.NOTEBOOK_SYNC_SECONDS))   # sleep과 달리 종료 신호가 오면 바로 깨어난다


def sync_once(client: NotebookClient):
    """처리 대상 Notebook을 한 걸음씩 진행하고 결과를 한 번에 저장한다.
    다른 WLM Pod가 이미 동기화 중이면 이번 주기는 건너뛴다"""
    with session_factory() as db:
        if not _acquire_reconciler_lock(db):
            return
        for row in _reconcile_targets(db):
            _reconcile_one(row, client)
        db.commit()


def _acquire_reconciler_lock(db) -> bool:
    """트랜잭션 단위 잠금을 시도한다 (기다리지 않음, 커밋하면 풀림)"""
    return db.scalar(text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": _RECONCILER_LOCK_KEY})


def _reconcile_targets(db) -> list[Notebook]:
    """삭제 완료·실패가 아닌 Notebook. 사용자 요청이 잠그고 있는 행은 이번 주기에 건너뛴다(skip_locked)"""
    query = (select(Notebook)
             .where(Notebook.state != NotebookState.DELETED,
                    Notebook.operation.not_in([NotebookOperation.FAILED, NotebookOperation.DELETE_FAILED]))
             .with_for_update(skip_locked=True))
    return db.scalars(query).all()


def _reconcile_one(row: Notebook, client: NotebookClient):
    """Notebook 하나를 한 걸음 진행한다. 실패하면 원인 코드를 남기고, 다른 Notebook 처리는 계속된다"""
    try:
        reconcile(row, client)
    except (GitLabError, NotebookOperationError) as error:
        row.mark_failed(error.code)               # 예: GITLAB_PROJECT_CREATE_FAILED, PVC_IN_USE
        logger.warning("Notebook operation failed: %s %s", row.id, error.code)
        return
    except Exception:
        row.mark_failed("CLUSTER_OPERATION_FAILED")   # 외부 응답 본문(토큰·manifest 포함 가능)은 저장·기록하지 않는다
        logger.warning("Notebook cluster operation failed: %s", row.id)
        return
    if row.operation_timed_out(config.NOTEBOOK_OPERATION_TIMEOUT):
        row.mark_failed("OPERATION_TIMEOUT")
