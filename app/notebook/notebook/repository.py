"""Notebook 테이블 조회·잠금."""
from sqlalchemy import select, text

from app.core.db import session
from app.notebook.enums import NotebookOperation, NotebookState
from app.notebook.notebook.model import Notebook

# 여러 WLM Pod 중 한 Pod만 reconcile하도록 잡는 advisory lock 키 (임의의 고정값)
_RECONCILER_LOCK_KEY = 72010908


class NotebookRepository:
    def create(self, row: Notebook) -> Notebook:
        session.add(row)
        session.flush()
        return row


    def get_by_id(self, notebook_id: str) -> Notebook | None:
        return session.get(Notebook, notebook_id)


    def get_all_not_deleted_by_workspace_id(self, workspace_id: str) -> list[Notebook]:
        """워크스페이스의 삭제되지 않은 Notebook"""
        stmt = select(Notebook).where(Notebook.state != NotebookState.DELETED, Notebook.workspace_id == workspace_id)
        return session.scalars(stmt).all()


    def lock_by_id(self, notebook_id: str) -> None:
        """같은 Notebook에 동시에 들어온 요청을 직렬화하고, 그동안 reconcile이 이 행을 건너뛰게 한다 (트랜잭션 종료 시 해제)"""
        session.execute(select(Notebook).where(Notebook.id == notebook_id).with_for_update())


    def lock_volumes_by_namespace(self, namespace: str) -> None:
        """같은 namespace의 생성 요청이 같은 볼륨을 동시에 가져가지 않도록 직렬화 (트랜잭션 종료 시 해제)"""
        session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:ns))"), {"ns": namespace})


    def try_lock_reconciler(self) -> bool:
        """reconcile 잠금을 시도한다 (기다리지 않음, 커밋하면 풀림). 다른 Pod가 잡고 있으면 False"""
        return session.scalar(text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": _RECONCILER_LOCK_KEY})


    def get_reconcile_targets(self) -> list[Notebook]:
        """삭제 완료·실패가 아닌 Notebook. 사용자 요청이 잠그고 있는 행은 이번 주기에 건너뛴다(skip_locked)"""
        stmt = (select(Notebook)
                .where(Notebook.state != NotebookState.DELETED,
                       Notebook.operation.not_in([NotebookOperation.FAILED, NotebookOperation.DELETE_FAILED]))
                .with_for_update(skip_locked=True))
        return session.scalars(stmt).all()
