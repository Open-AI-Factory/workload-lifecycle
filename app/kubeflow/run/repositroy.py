from sqlalchemy import exists, select

from app.core.db import session
from app.kubeflow.run.model import MlopsKfpStageRun


class KFPRunRepository():
    def create(self, kfp_run_model: MlopsKfpStageRun) -> MlopsKfpStageRun:
        session.add(kfp_run_model)
        session.flush()
        return kfp_run_model


    def get_by_pipeline_run_id(self, pipeline_run_id: int) -> MlopsKfpStageRun | None:
        stmt = select(MlopsKfpStageRun).where(
            MlopsKfpStageRun.pipeline_run_id == pipeline_run_id
        )
        return session.scalar(stmt)


    def exists_by_pipeline_run_id(self, pipeline_run_id: int) -> bool:
        stmt = select(exists().where(MlopsKfpStageRun.pipeline_run_id == pipeline_run_id))
        return session.scalar(stmt)


    def get_by_id(self, id: int) -> MlopsKfpStageRun | None:
        return session.get(MlopsKfpStageRun, id)