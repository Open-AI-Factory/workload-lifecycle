from sqlalchemy import BigInteger, Column, DateTime, ForeignKey, Integer, String, Text, func

from app.core.db import Base


class MlopsServingStageRun(Base):
    __tablename__ = "mlops_serving_stage_run"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    pipeline_run_id = Column(BigInteger, ForeignKey("pipeline_run.id", ondelete="RESTRICT"), nullable=False)
    isvc_name = Column(String(255), nullable=False)
    model_format = Column(String(50), nullable=False)
    min_replicas = Column(Integer, nullable=True)
    max_replicas = Column(Integer, nullable=True)
    k8s_namespace = Column(String(255), nullable=True)
    k8s_service_account = Column(String(255), nullable=False)
    kserve_isvc_name = Column(String(255), nullable=True)
    kserve_storage_uri = Column(String(255), nullable=True)
    kserve_state = Column(String(50), nullable=True)
    status = Column(String(50), nullable=False)
    error = Column(Text, nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    started_at = Column(DateTime, nullable=True)
    finished_at = Column(DateTime, nullable=True)