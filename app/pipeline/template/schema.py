from datetime import datetime

from pydantic import BaseModel

from app.jenkins.template.schema import DevopsStageCreate, DevopsStageRead
from app.kubeflow.template.schema import MlopsKfpStageCreate, MlopsKfpStageRead
from app.kserve.template.schema import MlopsServingStageCreate, MlopsServingStageRead


class PipelineInfo(BaseModel):
    name: str
    description: str | None = None


class PipelineTemplateCreate(BaseModel):
    pipeline_info: PipelineInfo
    devops_stage: DevopsStageCreate | None = None
    mlops_kfp_stage: MlopsKfpStageCreate | None = None
    mlops_serving_stage: MlopsServingStageCreate | None = None


class PipelineInfoRead(PipelineInfo):
    id: int
    version: int
    created_at: datetime


class PipelineTemplateRead(BaseModel):
    pipeline_info: PipelineInfoRead
    devops_stage: DevopsStageRead | None
    mlops_kfp_stage: MlopsKfpStageRead | None
    mlops_serving_stage: MlopsServingStageRead | None