from sqlalchemy import select, exists

from app.core.db import session
from app.core.enums import RunStatus
from app.pipeline.run.model import PipelineRun


class PipelineRunRepositroy:
    def create(self, run: PipelineRun) -> PipelineRun:
        session.add(run)
        session.flush()
        return run


    def get_all(self) -> list[PipelineRun]:
        stmt = select(PipelineRun).order_by(PipelineRun.created_at.desc())
        return session.scalars(stmt).all()


    def get_by_id(self, id: int) -> PipelineRun | None:
        return session.get(PipelineRun, id)


    def exists_by_name(self, name: str, template_id: int) -> bool:
        stmt = select(exists().where(PipelineRun.name==name, PipelineRun.template_id==template_id))
        return session.scalar(stmt)


    def exists_running_by_template_id(self, template_id: int) -> bool:
        stmt = select(exists().where(
            PipelineRun.template_id == template_id,
            PipelineRun.status.not_in([RunStatus.SUCCEEDED, RunStatus.FAILED]),
        ))
        return session.scalar(stmt)


    def exists_running_by_pipeline_name(self, pipeline_name: str) -> bool:
        stmt = select(exists().where(
            PipelineRun.pipeline_name == pipeline_name,
            PipelineRun.status.not_in([RunStatus.SUCCEEDED, RunStatus.FAILED]),
        ))
        return session.scalar(stmt)
