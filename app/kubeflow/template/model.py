from sqlalchemy import JSON, BigInteger, Column, DateTime, Float, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import relationship

from app.core.db import Base


class MlopsKfpStage(Base):
    __tablename__ = "mlops_kfp_stage"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    pipeline_template_id = Column(BigInteger, ForeignKey("pipeline_template.id", ondelete="RESTRICT"), nullable=False)
    pipeline_name = Column(String(255), nullable=False)
    k8s_namespace = Column(String(255), nullable=True)
    params = Column(JSON, nullable=True)
    kfp_pipeline_id = Column(String(255), nullable=True)
    kfp_pipeline_version_id = Column(String(255), nullable=True, unique=True)
    created_at = Column(DateTime, server_default=func.now())

    components = relationship(
        "MlopsKfpComponent",
        back_populates="kfp_stage",
        order_by="MlopsKfpComponent.step_order",
        lazy="selectin",
        passive_deletes=True,
    )


class MlopsKfpComponent(Base):
    __tablename__ = "mlops_kfp_component"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    mlops_kfp_stage_id = Column(BigInteger, ForeignKey("mlops_kfp_stage.id", ondelete="CASCADE"), nullable=False)
    name = Column(String(255), nullable=False)
    image_name = Column(String(255), nullable=False)
    params = Column(JSON, nullable=True)
    artifact_params = Column(JSON, nullable=True)
    command = Column(Text, nullable=False)
    arguments = Column(JSON, nullable=True)
    cpu = Column(Float, nullable=True)
    cpu_limit = Column(Float, nullable=True)
    mem = Column(String(255), nullable=True)
    mem_limit = Column(String(255), nullable=True)
    gpu = Column(Integer, nullable=True)
    step_order = Column(Integer, nullable=False)
    created_at = Column(DateTime, server_default=func.now())

    kfp_stage = relationship("MlopsKfpStage", back_populates="components", lazy="joined")
