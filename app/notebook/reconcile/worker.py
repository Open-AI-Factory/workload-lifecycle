"""Notebook 백그라운드 동기화 스레드.

앱 시작 시 start_worker()로 띄우고, NOTEBOOK_SYNC_SECONDS마다 reconcile_service.sync_once()가
처리 대상 Notebook을 reconciler.py로 한 걸음씩 진행한 뒤 결과(상태·오류 코드)를 DB에 저장한다.
"""
import logging
import threading

from app.core.config import config
from app.notebook import reconcile_service
from app.notebook.k8s.client import NotebookClient

logger = logging.getLogger(__name__)


def start_worker() -> tuple[threading.Event, threading.Thread]:
    """동기화 스레드를 띄우고 (종료 신호, 스레드)를 돌려준다. 앱 종료 시 신호를 set()하고 join()한다"""
    stop = threading.Event()
    thread = threading.Thread(target=worker, args=(stop,), name="notebook-reconciler", daemon=True)
    thread.start()
    return stop, thread


def worker(stop: threading.Event):
    """종료 신호가 올 때까지 NOTEBOOK_SYNC_SECONDS마다 reconcile_service.sync_once를 실행한다.
    kubernetes python client는 동기(blocking) API라 별도 스레드에서 돌린다. 실패해도 루프는 계속되고
    다음 주기에 클라이언트를 새로 만든다"""
    client = None
    while not stop.is_set():
        try:
            if client is None:
                client = NotebookClient()
            reconcile_service.sync_once(client)
        except Exception:
            logger.warning("Notebook reconciliation unavailable")
            client = None
        stop.wait(max(1, config.NOTEBOOK_SYNC_SECONDS))   # sleep과 달리 종료 신호가 오면 바로 깨어난다
