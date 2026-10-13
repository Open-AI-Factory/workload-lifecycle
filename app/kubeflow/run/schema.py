from datetime import datetime

from pydantic import BaseModel

from app.core.enums import RunStatus
from app.kubeflow.enums import KfpParamDataType, KfpParamValueType


class KfpRunInfo(BaseModel):
    id: int
    template_id: int
    name: str
    description: str | None = None


class KfpRunComponentImage(BaseModel):
    component_name: str
    image_tag: str


class KfpRunParameter(BaseModel):
    name: str
    value: str | int | float | bool | list | dict


class MlopsKfpStageRunCreate(BaseModel):
    k8s_service_account: str | None = None  # harbor secret용 sa (프로젝트가 public인 경우 null 가능)
    image_tags: list[KfpRunComponentImage]
    pipeline_params: list[KfpRunParameter]
    enable_caching: bool = True


class KfpRunComponentImageRead(KfpRunComponentImage):
    image_name: str


class KfpRunParameterRead(KfpRunParameter):
    data_type: KfpParamDataType
    default_value: KfpParamValueType


class MlopsKfpStageRunRead(MlopsKfpStageRunCreate):
    id: int
    image_tags: list[KfpRunComponentImageRead]
    pipeline_params: list[KfpRunParameterRead]
    status: RunStatus
    kfp_state: str | None
    kfp_run_id: str | None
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