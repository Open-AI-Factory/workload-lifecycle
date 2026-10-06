from datetime import datetime

from pydantic import BaseModel

from app.core.enums import RunStatus


class KfpRunInfo(BaseModel):
    id: int
    template_id: int
    name: str
    description: str | None = None


# class KfpRunClientDetail(BaseModel):
#     state: str
#     created_at: datetime | None = None
#     finished_at: datetime | None = None
#     error_message: str | None = None


class KfpComponentImageTag(BaseModel):
    component_name: str
    image_tag: str


class KfpRunParameterValue(BaseModel):
    name: str
    value: str | int | float | bool | list | dict


class MlopsKfpStageRunCreate(BaseModel):
    k8s_service_account: str | None = None
    image_tags: list[KfpComponentImageTag]
    pipeline_params: list[KfpRunParameterValue]
    enable_caching: bool = True


class MlopsKfpStageRunRead(MlopsKfpStageRunCreate):
    id: int
    status: RunStatus
    kfp_state: str | None
    error: str | None
    started_at: datetime | None
    finished_at: datetime | None


class MlmdArtifactParameterRead(BaseModel):
    name: str
    direction_type: str     # ["Input", "Output"]
    artifact_type: str      # ["Artifact", "Dataset", "Model", "Metrics", ...]
    uri: str


class MlmdComponentRunRead(BaseModel):
    name: str
    status: str
    artifact_params: list[MlmdArtifactParameterRead] = []
    created_at: str = ""
    finished_at: str = ""