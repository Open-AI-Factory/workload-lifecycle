from sqlalchemy import select

from app.core.db import session
from app.core.enums import RunStatus
from app.pipeline.run.model import PipelineRun


class PipelineRunRepositroy():
    def create(self, run: PipelineRun) -> PipelineRun:
        session.add(run)
        session.flush()
        return run


    def get_all(self) -> list[PipelineRun]:
        stmt = select(PipelineRun).order_by(PipelineRun.created_at.desc())
        return session.scalars(stmt).all()


    def get_by_id(self, id: int) -> PipelineRun | None:
        return session.get(PipelineRun, id)
