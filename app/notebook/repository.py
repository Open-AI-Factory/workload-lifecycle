"""Notebook 테이블 조회·잠금."""
from sqlalchemy import select, text

from app.notebook.enums import NotebookOperation, NotebookState
from app.notebook.model import Notebook

# 여러 WLM Pod 중 한 Pod만 reconcile하도록 잡는 advisory lock 키 (임의의 고정값)
_RECONCILER_LOCK_KEY = 72010908


def find_notebook(db, notebook_id: str) -> Notebook | None:
    return db.get(Notebook, notebook_id)


def find_notebooks(db, workspace_id: str) -> list[Notebook]:
    """워크스페이스의 삭제되지 않은 Notebook"""
    query = select(Notebook).where(Notebook.state != NotebookState.DELETED, Notebook.workspace_id == workspace_id)
    return db.scalars(query).all()


def lock_notebook(db, notebook_id: str) -> None:
    """같은 Notebook에 동시에 들어온 요청을 직렬화하고, 그동안 reconcile이 이 행을 건너뛰게 한다 (트랜잭션 종료 시 해제)"""
    db.execute(select(Notebook).where(Notebook.id == notebook_id).with_for_update())


def lock_namespace_volumes(db, namespace: str) -> None:
    """같은 namespace의 생성 요청이 같은 볼륨을 동시에 가져가지 않도록 직렬화 (트랜잭션 종료 시 해제)"""
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:ns))"), {"ns": namespace})


def add_notebook(db, row: Notebook) -> None:
    db.add(row)


def try_lock_reconciler(db) -> bool:
    """reconcile 잠금을 시도한다 (기다리지 않음, 커밋하면 풀림). 다른 Pod가 잡고 있으면 False"""
    return db.scalar(text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": _RECONCILER_LOCK_KEY})


def find_reconcile_targets(db) -> list[Notebook]:
    """삭제 완료·실패가 아닌 Notebook. 사용자 요청이 잠그고 있는 행은 이번 주기에 건너뛴다(skip_locked)"""
    query = (select(Notebook)
             .where(Notebook.state != NotebookState.DELETED,
                    Notebook.operation.not_in([NotebookOperation.FAILED, NotebookOperation.DELETE_FAILED]))
             .with_for_update(skip_locked=True))
    return db.scalars(query).all()
