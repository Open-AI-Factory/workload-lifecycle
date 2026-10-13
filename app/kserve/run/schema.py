from datetime import datetime

from pydantic import BaseModel

from app.core.enums import RunStatus


class KserveRunInfo(BaseModel):
    id: int
    template_id: int
    name: str
    description: str | None = None


class MlopsServingStageRunDetailRead(BaseModel):
    id: int
    kserve_isvc_name: str | None
    kserve_storage_uri: str | None
    kserve_state: str | None
    status: RunStatus
    error: str | None
    started_at: datetime | None
    finished_at: datetime | None