from ast import stmt

from numpy import delete
from sqlalchemy import exists, func, select, delete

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


    def get_latest_by_name(self, name: str) -> PipelineTemplate | None:
        stmt = (
            select(PipelineTemplate)
            .where(PipelineTemplate.name == name)
            .order_by(PipelineTemplate.version.desc())
            .limit(1)
        )
        return session.scalar(stmt)


    def get_versions_by_name(self, name: str) -> list[PipelineTemplate]:
        stmt = (
            select(PipelineTemplate)
            .where(PipelineTemplate.name == name)
            .order_by(PipelineTemplate.version.desc())
        )
        return session.scalars(stmt).all()


    def get_latests(self) -> list[PipelineTemplate]:
        subq = (
            select(PipelineTemplate.name, func.max(PipelineTemplate.version).label("max_version"))
            .group_by(PipelineTemplate.name)
            .subquery()
        )
        stmt = (
            select(PipelineTemplate)
            .join(
                subq,
                (PipelineTemplate.name == subq.c.name) & (PipelineTemplate.version == subq.c.max_version),
            )
            .order_by(PipelineTemplate.created_at.desc())
        )
        return session.scalars(stmt).all()


    def get_version_by_id(self, id: int) -> PipelineTemplate | None:
        return session.get(PipelineTemplate, id)


    def count_by_name(self, name: str) -> int:
        stmt = select(func.count()).select_from(PipelineTemplate).where(PipelineTemplate.name == name)
        return session.scalar(stmt)


    def delete_by_name(self, name: str) -> None:
        stmt = delete(PipelineTemplate).where(PipelineTemplate.name==name)
        session.execute(stmt)


    def delete_by_id(self, id: int) -> None:
        stmt = delete(PipelineTemplate).where(PipelineTemplate.id==id)
        session.execute(stmt)