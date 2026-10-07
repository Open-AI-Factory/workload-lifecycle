from typing import Literal

from pydantic import BaseModel, Field

from app.kubeflow.enums import KfpParamDataType, KfpParamValueType


class KfpPipelineInfo(BaseModel):
    id: int
    version: int = Field(ge=1)
    name: str
    description: str | None = None


class KfpParameterCreate(BaseModel):
    name: str
    data_type: KfpParamDataType
    default_value: KfpParamValueType = None


class KfpArtifactParameterCreate(BaseModel):
    name: str
    direction_type: Literal["Input", "Output"]
    artifact_type: Literal["Artifact", "Dataset", "Model", "Metrics"]
    source_component_name: str | None = None


class KfpCommandArgumentCreate(BaseModel):
    flag: str
    param_name: str = Field(examples=["train_set.path", "epoch"])


class KfpComponentCreate(BaseModel):
    name: str
    image_name: str
    params: list[KfpParameterCreate] = []
    artifact_params: list[KfpArtifactParameterCreate] = []
    command: str
    arguments: list[KfpCommandArgumentCreate] = []
    step_order: int
    cpu: float | None = None
    cpu_limit: float | None = None
    mem: str | None = None
    mem_limit: str | None = None
    gpu_limit: int | None = None
    step_order: int


class MlopsKfpStageCreate(BaseModel):
    k8s_namespace: str
    components: list[KfpComponentCreate]
    params: list[KfpParameterCreate] = []


class KfpComponentRead(KfpComponentCreate):
    id: int


class MlopsKfpStageRead(MlopsKfpStageCreate):
    id: int
    components: list[KfpComponentRead]
    kfp_pipeline_id: str
    kfp_pipeline_version_id: str | None