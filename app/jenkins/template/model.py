from sqlalchemy import JSON, BigInteger, Column, DateTime, ForeignKey, Integer, String, func

from app.core.db import Base


class DevopsStage(Base):
    __tablename__ = "devops_stage"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    pipeline_template_id = Column(BigInteger, ForeignKey("pipeline_template.id", ondelete="RESTRICT"), nullable=False)
    pipeline_name = Column(String(255), nullable=False)
    pipeline_version = Column(Integer, nullable=False)
    notebook_id = Column(BigInteger, nullable=False)
    git_url = Column(String(255), nullable=False) 
    git_branch = Column(String(255), nullable=False)
    # DevopsImageCreate 목록 (dockerfile_path, harbor_project, artifact_name)
    images = Column(JSON, nullable=False)
    jenkins_item_name = Column(String(255), nullable=True, unique=True)
    created_at = Column(DateTime, server_default=func.now())
