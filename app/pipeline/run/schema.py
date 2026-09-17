from pydantic import BaseModel

from app.kubeflow.run.schema import MlopsKfpStageRunCreate


class PipelineRunInfo(BaseModel):
    name: str
    template_id: int
    description: str | None = None


class PipelineRunCreate(BaseModel):
    run_info: PipelineRunInfo
    devops_stage: None = None
    mlops_kfp_stage: MlopsKfpStageRunCreate | None = None
    # mlops_serving_stage: None = None
