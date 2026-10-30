from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, JSON, String, Text, func
from app.core.db import Base
from app.notebook.enums import NotebookDesiredState, NotebookOperation, NotebookState, NotebookStatus
from app.notebook.notebook.spec import NotebookSpec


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

    @property
    def notebook_spec(self) -> NotebookSpec:
        """spec(JSON)을 속성으로 읽는 객체. 값을 바꿀 때는 with_*로 만든 새 객체의 .raw를 row.spec에 넣는다"""
        return NotebookSpec(self.spec)

    @property
    def is_ready(self) -> bool:
        """실행 중이고 진행 중인 작업이 없으며, 계속 실행 상태를 원하는지 (접속 URL을 줄 수 있는 상태)"""
        if self.state != NotebookState.RUNNING:
            return False
        if self.operation != NotebookOperation.NONE:
            return False
        return self.desired_state == NotebookDesiredState.RUNNING

    @property
    def status(self) -> NotebookStatus:
        """화면 표시용 상태: 진행 중이거나 실패한 작업(operation)이 있으면 그 작업, 없으면 관찰된 상태(state).
        작업이 상태보다 먼저라서, 중지가 실패해 state가 아직 RUNNING이어도 FAILED로 보인다"""
        if self.operation == NotebookOperation.FORCE_DELETING:
            return NotebookStatus.DELETING
        if self.operation != NotebookOperation.NONE:
            return NotebookStatus(self.operation)
        return NotebookStatus(self.state)

    @property
    def is_route_ready(self) -> bool:
        """reconcile이 마지막으로 확인한 접속 경로(Service·VirtualService) 준비 여부"""
        return self.notebook_spec.access_routing_ready

    @property
    def is_deleting(self) -> bool:
        """삭제(일반·강제)가 진행 중인지"""
        return self.operation in (NotebookOperation.DELETING, NotebookOperation.FORCE_DELETING)

    @property
    def is_delete_requested(self) -> bool:
        """삭제를 요청받은 뒤인지 (진행 중이거나, 실패해 강제 삭제를 기다림). 이후에는 삭제만 할 수 있다"""
        return self.is_deleting or self.operation == NotebookOperation.DELETE_FAILED

    @property
    def accepts_operation(self) -> bool:
        """시작·중지를 새로 받을 수 있는지 (진행 중인 작업이 없거나 직전 작업이 실패)"""
        return self.operation in (NotebookOperation.NONE, NotebookOperation.FAILED)

    def request_delete(self, policies: dict | None, force: bool) -> None:
        """삭제 요청을 기록한다. policies(볼륨별 RETAIN·DELETE)를 주면 바꾸고, 생략하면 기존 정책을 유지한다"""
        if policies is not None:
            self.policies = policies
        self.operation = NotebookOperation.FORCE_DELETING if force else NotebookOperation.DELETING
        self._start_operation(NotebookDesiredState.DELETED)

    def request_state(self, desired: str) -> None:
        """시작(RUNNING)·중지(STOPPED) 요청을 기록한다"""
        self.operation = NotebookOperation.STARTING if desired == NotebookDesiredState.RUNNING else NotebookOperation.STOPPING
        self._start_operation(desired)

    def _start_operation(self, desired: str) -> None:
        self.desired_state = desired
        self.operation_started_at = datetime.now(timezone.utc)
        self.error = None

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
