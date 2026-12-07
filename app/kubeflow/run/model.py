from sqlalchemy import JSON, BigInteger, Boolean, Column, DateTime, ForeignKey, String, Text, func

from app.core.db import Base


class MlopsKfpStageRun(Base):
    __tablename__ = "mlops_kfp_stage_run"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    pipeline_run_id = Column(BigInteger, ForeignKey("pipeline_run.id", ondelete="RESTRICT"), nullable=False)
    k8s_service_account = Column(String(255), nullable=True)
    image_tags = Column(JSON, nullable=False)
    params = Column(JSON, nullable=True)
    enable_caching = Column(Boolean, nullable=False)
    kfp_run_id = Column(String(255), nullable=True, unique=True)
    status = Column(String(50), nullable=False)
    kfp_state = Column(String(50), nullable=True)
    error = Column(Text, nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    started_at = Column(DateTime, nullable=True)
    finished_at = Column(DateTime, nullable=True)