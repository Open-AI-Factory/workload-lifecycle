from sqlalchemy import delete, select

from app.core.db import session
from app.kubeflow.template.model import MlopsKfpStage


class KFPTemplateRepository():
    def create(self, kfp_stage: MlopsKfpStage) -> MlopsKfpStage:
        session.add(kfp_stage)
        session.flush()
        return kfp_stage


    def get_by_pipeline_template_id(self, pipeline_template_id: int) -> MlopsKfpStage | None:
        stmt = select(MlopsKfpStage).where(
            MlopsKfpStage.pipeline_template_id==pipeline_template_id
        )
        return session.scalar(stmt)


    def get_one_by_pipeline_name(self, pipeline_name: str) -> MlopsKfpStage | None:
        stmt = select(MlopsKfpStage).where(
            MlopsKfpStage.pipeline_name==pipeline_name
        )
        return session.scalar(stmt)


    def get_all_by_pipeline_name(self, pipeline_name: str) -> list[MlopsKfpStage]:
        stmt = select(MlopsKfpStage).where(
            MlopsKfpStage.pipeline_name==pipeline_name
        )
        return session.scalars(stmt).all()


    def delete_by_kfp_pipeline_name(self, pipeline_name: str):
        stmt = delete(MlopsKfpStage).where(
            MlopsKfpStage.pipeline_name==pipeline_name
        )
        session.execute(stmt)


    def delete_by_pipeline_template_id(self, pipeline_template_id: int):
        stmt = delete(MlopsKfpStage).where(
            MlopsKfpStage.pipeline_template_id==pipeline_template_id
        )
        session.execute(stmt)
        