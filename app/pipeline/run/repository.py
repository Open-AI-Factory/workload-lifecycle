from app.core.db import session
from app.core.enums import RunStatus
from app.pipeline.run.model import PipelineRun


class PipelineRunRepositroy():
    def create(self, run: PipelineRun) -> PipelineRun:
        session.add(run)
        session.flush()
        return run


    def get_by_id(self, run_id: int) -> PipelineRun:
        return session.get(PipelineRun, run_id)
