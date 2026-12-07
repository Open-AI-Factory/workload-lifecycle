from sqlalchemy import JSON, BigInteger, Column, DateTime, ForeignKey, Integer, String, Text, func

from app.core.db import Base


class DevopsStageRun(Base):
    __tablename__ = "devops_stage_run"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    pipeline_run_id = Column(BigInteger, ForeignKey("pipeline_run.id", ondelete="RESTRICT"), nullable=False)
    jenkins_item_name = Column(String(255), nullable=False)
    git_url = Column(String(255), nullable=False)
    git_branch = Column(String(255), nullable=False)
    # DevopsRunImageTag 목록 (dockerfile_path, harbor_project, artifact_name, image_tag)
    image_tags = Column(JSON, nullable=False)
    jenkins_queue_id = Column(BigInteger, nullable=True)
    jenkins_build_number = Column(Integer, nullable=True)
    status = Column(String(50), nullable=False)
    jenkins_state = Column(String(50), nullable=True)
    error = Column(Text, nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    started_at = Column(DateTime, nullable=True)
    finished_at = Column(DateTime, nullable=True)
