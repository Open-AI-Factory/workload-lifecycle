from sqlalchemy import BigInteger, Column, DateTime, ForeignKey, Integer, String, Text, func

from app.core.db import Base


class PipelineRun(Base):
    __tablename__ = "pipeline_run"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    name = Column(String(255), nullable=False)
    template_id = Column(BigInteger, ForeignKey("pipeline_template.id", ondelete="RESTRICT"), nullable=False)
    pipeline_name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    status = Column(String(50), nullable=False)
    run_type = Column(String(50), nullable=False)
    error = Column(Text, nullable=True)
    error_from = Column(String(50), nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    finished_at = Column(DateTime, nullable=True)