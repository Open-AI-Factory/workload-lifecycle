from sqlalchemy import exists, select

from app.core.db import session
from app.pipeline.template.model import PipelineTemplate


class PipelineTemplateRepository():
    def exists_by_name(self, name: str) -> bool:
        stmt = select(exists().where(PipelineTemplate.name==name))
        return session.scalar(stmt)


    def create(self, template: PipelineTemplate) -> PipelineTemplate:
        session.add(template)
        session.commit()
        return template