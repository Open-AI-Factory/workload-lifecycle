from sqlalchemy import exists, select

from app.core.db import session
from app.jenkins.run.model import DevopsStageRun


class DevopsRunRepository:
    def create(self, devops_run_model: DevopsStageRun) -> DevopsStageRun:
        session.add(devops_run_model)
        session.flush()
        return devops_run_model


    def get_by_pipeline_run_id(self, pipeline_run_id: int) -> DevopsStageRun | None:
        stmt = select(DevopsStageRun).where(DevopsStageRun.pipeline_run_id == pipeline_run_id)
        return session.scalar(stmt)


    def exists_by_pipeline_run_id(self, pipeline_run_id: int) -> bool:
        stmt = select(exists().where(DevopsStageRun.pipeline_run_id == pipeline_run_id))
        return session.scalar(stmt)
