from sqlalchemy import BigInteger, Column, DateTime, Integer, String, Text, func

from app.core.db import Base


class PipelineTemplate(Base):
    __tablename__ = "pipeline_template"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    name = Column(String(255), nullable=False)
    version = Column(Integer, nullable=False)
    description = Column(Text, nullable=True)
    created_at = Column(DateTime, server_default=func.now())
