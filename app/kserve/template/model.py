from sqlalchemy import BigInteger, Column, DateTime, ForeignKey, Integer, String, func

from app.core.db import Base


class MlopsServingStage(Base):
    __tablename__ = "mlops_serving_stage"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    pipeline_template_id = Column(BigInteger, ForeignKey("pipeline_template.id", ondelete="RESTRICT"), nullable=False)
    pipeline_name = Column(String(255), nullable=False)
    pipeline_version = Column(Integer, nullable=False)
    k8s_namespace = Column(String(255), nullable=True)
    k8s_service_account = Column(String(255), nullable=False)
    isvc_name = Column(String(255), nullable=False)
    model_format = Column(String(50), nullable=False)
    min_replicas = Column(Integer, nullable=True)
    max_replicas = Column(Integer, nullable=True)
    # KFP 모델 아티팩트 참조 (이 데이터 기반으로 storage_uri 생성) - 프로토타입 이후 model registry 기반 데이터로 변경
    model_artifact_component_name = Column(String(255), nullable=False)
    model_artifact_param_name = Column(String(255), nullable=False)
    created_at = Column(DateTime, server_default=func.now())
