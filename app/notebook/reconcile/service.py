"""Notebook 동기화 한 주기 처리 (백그라운드 스레드에서 worker가 호출).

처리 대상 Notebook을 reconciler.py로 한 걸음씩 진행하고 결과(상태·오류 코드)를 한 트랜잭션으로 저장한다.
"""
import logging

from app.core.config import config
from app.core.db import transactional_new
from app.gitlab.client_exception import GitLabError
from app.notebook.exception import NotebookOperationError
from app.notebook.k8s.client import NotebookClient
from app.notebook.notebook.model import Notebook
from app.notebook.reconcile.reconciler import reconcile
from app.notebook.notebook.repository import NotebookRepository

logger = logging.getLogger(__name__)


class ReconcileService:
    def __init__(self, repo: NotebookRepository):
        self.repo = repo


    @transactional_new
    def sync_once(self, client: NotebookClient):
        """처리 대상 Notebook을 한 걸음씩 진행하고 결과를 한 번에 저장한다 (한 주기 = 한 트랜잭션, 커밋하면 reconcile 잠금이 풀린다).
        다른 WLM Pod가 이미 동기화 중이면 이번 주기는 건너뛴다"""
        if not self.repo.try_lock_reconciler():
            return
        for row in self.repo.get_reconcile_targets():
            self._reconcile_one(row, client)


    def _reconcile_one(self, row: Notebook, client: NotebookClient):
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
