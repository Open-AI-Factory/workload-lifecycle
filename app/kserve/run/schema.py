from datetime import datetime

from pydantic import BaseModel

from app.core.enums import RunStatus


class KserveRunInfo(BaseModel):
    id: int
    template_id: int
    name: str
    description: str | None = None


class MlopsServingStageRunRead(BaseModel):
    id: int
    isvc_name: str
    model_format: str
    min_replicas: int | None
    max_replicas: int | None
    k8s_namespace: str | None
    k8s_service_account: str
    kserve_isvc_name: str | None
    kserve_storage_uri: str | None
    kserve_state: str | None
    status: RunStatus
    error: str | None
    started_at: datetime | None
    finished_at: datetime | None


class KserveRunDetailRead(BaseModel):
    url: str | None
    internal_url: str | None
    runtime_name: str | None
    deployment_mode: str | None
