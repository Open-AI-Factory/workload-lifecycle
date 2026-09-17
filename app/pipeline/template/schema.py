from datetime import datetime

from pydantic import BaseModel

from app.kubeflow.template.schema import MlopsKfpStageCreate, MlopsKfpStageRead


class PipelineInfo(BaseModel):
    name: str
    description: str | None = None


class PipelineTemplateCreate(BaseModel):
    pipeline_info: PipelineInfo
    devops_stage: None = None
    mlops_kfp_stage: MlopsKfpStageCreate | None = None
    mlops_serving_stage: None = None


class PipelineInfoRead(PipelineInfo):
    id: int
    version: int
    created_at: datetime


class PipelineTemplateRead(BaseModel):
    pipeline_info: PipelineInfoRead
    devops_stage: None = None
    mlops_kfp_stage: MlopsKfpStageRead | None
    mlops_serving_stage: None = None