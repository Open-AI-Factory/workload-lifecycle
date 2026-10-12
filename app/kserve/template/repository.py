from sqlalchemy import delete, select

from app.core.db import session
from app.kserve.template.model import MlopsServingStage


class KserveTemplateRepository():
    def create(self, serving_stage: MlopsServingStage) -> MlopsServingStage:
        session.add(serving_stage)
        session.flush()
        return serving_stage


    def get_one_by_pipeline_name(self, pipeline_name: str) -> MlopsServingStage | None:
        stmt = select(MlopsServingStage).where(MlopsServingStage.pipeline_name == pipeline_name)
        return session.scalar(stmt)


    def get_one_by_isvc_name_in_other_pipeline(self, isvc_name: str, pipeline_name: str) -> MlopsServingStage | None:
        stmt = select(MlopsServingStage).where(
            MlopsServingStage.isvc_name == isvc_name,
            MlopsServingStage.pipeline_name != pipeline_name,
        )
        return session.scalar(stmt)


    def get_by_pipeline_template_id(self, pipeline_template_id: int) -> MlopsServingStage | None:
            stmt = select(MlopsServingStage).where(
                MlopsServingStage.pipeline_template_id==pipeline_template_id
            )
            return session.scalar(stmt)


    def delete_by_pipeline_name(self, pipeline_name: str):
        stmt = delete(MlopsServingStage).where(
            MlopsServingStage.pipeline_name==pipeline_name
        )
        session.execute(stmt)


    def delete_by_pipeline_template_id(self, pipeline_template_id: int):
        stmt = delete(MlopsServingStage).where(
            MlopsServingStage.pipeline_template_id==pipeline_template_id
        )
        session.execute(stmt)