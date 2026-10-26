from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.core.enums import RunStatus
from app.jenkins.run.schema import DevopsStageRunCreate, DevopsStageRunRead
from app.kubeflow.run.schema import MlopsKfpStageRunCreate, MlopsKfpStageRunRead
from app.kserve.run.schema import MlopsServingStageRunRead


class PipelineRunInfo(BaseModel):
    name: str
    template_id: int
    description: str | None = None
    run_type: Literal["ONE_OFF", "RECURRING"] = "ONE_OFF"


class PipelineRunCreate(BaseModel):
    run_info: PipelineRunInfo
    devops_stage: DevopsStageRunCreate | None = None
    mlops_kfp_stage: MlopsKfpStageRunCreate | None = None
    mlops_serving_stage: None = None    # 템플릿 내용 그대로 사용


class PipelineRunInfoRead(PipelineRunInfo):
    id: int
    template_id: int | None # 템플릿 삭제된 경우 None
    pipeline_name: str
    status: RunStatus
    error: str | None
    error_from: str | None
    created_at: datetime
    finished_at: datetime | None


class PipelineRunRead(BaseModel):
    run_info: PipelineRunInfoRead
    devops_stage: DevopsStageRunRead | None = None
    mlops_kfp_stage: MlopsKfpStageRunRead | None = None
    mlops_serving_stage: MlopsServingStageRunRead | None = None