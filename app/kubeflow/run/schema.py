from pydantic import BaseModel


class TotalRunInfo(BaseModel):
    id: int
    template_id: int
    name: str
    description: str | None = None


class KfpComponentImageTag(BaseModel):
    component_name: str
    image_tag: str


class KfpParameterRunValue(BaseModel):
    name: str
    value: str | int | float | bool | list | dict


class MlopsKfpStageRunCreate(BaseModel):
    k8s_service_account: str | None = None
    image_tags: list[KfpComponentImageTag]
    pipeline_params: list[KfpParameterRunValue]
    enable_caching: bool = True