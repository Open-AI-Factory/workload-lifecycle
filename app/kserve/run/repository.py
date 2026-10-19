from sqlalchemy import exists, select

from app.core.db import session
from app.kserve.run.model import MlopsServingStageRun


class KserveRunRepository():
    def create(self, kserve_run_model: MlopsServingStageRun) -> MlopsServingStageRun:
        session.add(kserve_run_model)
        session.flush()
        return kserve_run_model


    def get_by_pipeline_run_id(self, pipeline_run_id: int) -> MlopsServingStageRun | None:
        stmt = select(MlopsServingStageRun).where(MlopsServingStageRun.pipeline_run_id == pipeline_run_id)
        return session.scalar(stmt)


    def exists_by_pipeline_run_id(self, pipeline_run_id: int) -> bool:
        stmt = select(exists().where(MlopsServingStageRun.pipeline_run_id == pipeline_run_id))
        return session.scalar(stmt)


    def get_by_id(self, id: int) -> MlopsServingStageRun | None:
        return session.get(MlopsServingStageRun, id)