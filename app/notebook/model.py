from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, JSON, String, Text, func
from app.core.db import Base
from app.notebook.enums import NotebookDesiredState, NotebookOperation, NotebookState


class Notebook(Base):
    __tablename__ = "notebooks"
    id = Column(String(63), primary_key=True)
    workspace_id = Column(String(128), nullable=False, index=True, default="default")
    namespace = Column(String(63), nullable=False)
    spec = Column(JSON, nullable=False)
    desired_state = Column(String(32), nullable=False, default=NotebookDesiredState.RUNNING)
    state = Column(String(32), nullable=False, default=NotebookState.PENDING)
    operation = Column(String(32), nullable=False, default=NotebookOperation.CREATING)
    policies = Column(JSON, nullable=False, default=dict)
    conditions = Column(JSON, nullable=False, default=list)
    error = Column(Text)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    operation_started_at = Column(DateTime(timezone=True), server_default=func.now())

    def mark_failed(self, code: str) -> None:
        """진행 중이던 작업을 실패로 표시하고 원인 코드(reasonCode)를 남긴다.
        삭제 중이었으면 DELETE_FAILED(강제 삭제 가능), 그 외에는 FAILED"""
        if self.desired_state == NotebookDesiredState.DELETED:
            self.operation = NotebookOperation.DELETE_FAILED
        else:
            self.operation = NotebookOperation.FAILED
        self.error = code

    def operation_timed_out(self, timeout_seconds: int) -> bool:
        """진행 중인 작업이 시작된 지 timeout_seconds를 넘겼는지 (진행 중인 작업이 없으면 False)"""
        if self.operation == NotebookOperation.NONE:
            return False
        elapsed = datetime.now(timezone.utc) - self.operation_started_at
        return elapsed.total_seconds() > timeout_seconds
