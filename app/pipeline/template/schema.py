from pydantic import BaseModel

from app.kubeflow.template.schema import MlopsKfpStageCreate


class PipelineInfo(BaseModel):
    name: str
    description: str | None = None


class PipelineTemplateCreate(BaseModel):
    pipeline_info: PipelineInfo
    devops_stage: None = None
    mlops_kfp_stage: MlopsKfpStageCreate | None = None
    mlops_serving_stage: None = None
