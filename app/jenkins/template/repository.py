from sqlalchemy import delete, select

from app.core.db import session
from app.jenkins.template.model import DevopsStage


class DevopsTemplateRepository:
    def create(self, devops_stage: DevopsStage) -> DevopsStage:
        session.add(devops_stage)
        session.flush()
        return devops_stage


    def get_by_pipeline_template_id(self, pipeline_template_id: int) -> DevopsStage | None:
        stmt = select(DevopsStage).where(DevopsStage.pipeline_template_id == pipeline_template_id)
        return session.scalar(stmt)


    def get_all_by_pipeline_name(self, pipeline_name: str) -> list[DevopsStage]:
        stmt = select(DevopsStage).where(DevopsStage.pipeline_name == pipeline_name)
        return list(session.scalars(stmt).all())


    def delete_by_pipeline_name(self, pipeline_name: str) -> None:
        stmt = delete(DevopsStage).where(DevopsStage.pipeline_name == pipeline_name)
        session.execute(stmt)


    def delete_by_pipeline_template_id(self, pipeline_template_id: int) -> None:
        stmt = delete(DevopsStage).where(DevopsStage.pipeline_template_id == pipeline_template_id)
        session.execute(stmt)
