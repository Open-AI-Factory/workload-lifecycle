from sqlalchemy import Column, DateTime, JSON, String, Text, func
from app.core.db import Base


class Notebook(Base):
    __tablename__ = "notebooks"
    id = Column(String(63), primary_key=True)
    owner = Column(String(255), nullable=False, index=True)
    workspace_id = Column(String(128), nullable=False, index=True, default="default")
    namespace = Column(String(63), nullable=False)
    spec = Column(JSON, nullable=False)
    desired_state = Column(String(32), nullable=False, default="RUNNING")
    state = Column(String(32), nullable=False, default="PENDING")
    operation = Column(String(32), nullable=False, default="CREATING")
    policies = Column(JSON, nullable=False, default=dict)
    conditions = Column(JSON, nullable=False, default=list)
    error = Column(Text)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    operation_started_at = Column(DateTime(timezone=True), server_default=func.now())
