from pydantic import BaseModel



class KservePipelineInfo(BaseModel):
    id: int
    version: int
    name: str
    description: str | None = None


class MlopsServingStageCreate(BaseModel):
    isvc_name: str
    k8s_namespace: str | None = None
    model_format: str
    k8s_service_account: str
    min_replicas: int | None = None
    max_replicas: int | None = None
    model_artifact_component_name: str
    model_artifact_param_name: str


class MlopsServingStageRead(MlopsServingStageCreate):
    id: int
    pipeline_version: int