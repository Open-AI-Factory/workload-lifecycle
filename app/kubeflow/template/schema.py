from typing import Literal

from pydantic import BaseModel, Field, ConfigDict


class KfpPipelineInfo(BaseModel):
    id: int
    version: int
    name: str
    description: str | None = None


class KfpParameterCreate(BaseModel):
    name: str
    data_type: Literal["str", "int", "float", "bool", "list", "dict"]
    default_value: str | int | float | bool | list | dict | None = None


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
    k8s_namespace: str | None = None
    components: list[KfpComponentCreate]
    params: list[KfpParameterCreate] = []


    

# class KfpComponentResponse(BaseModel):
#     id: int
#     name: str
#     image_name: str
#     command: str
#     step_order: int

#     model_config = ConfigDict(from_attributes=True)


# class MlopsKfpStageResponse(BaseModel):
#     id: int
#     k8s_namespace: str | None
#     kfp_pipeline_id: str | None
#     components: list[KfpComponentResponse]

#     model_config = ConfigDict(from_attributes=True)
