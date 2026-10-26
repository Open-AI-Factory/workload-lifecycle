from datetime import datetime

from pydantic import BaseModel

from app.core.enums import RunStatus


class DevopsRunInfo(BaseModel):
    id: int
    template_id: int
    name: str
    description: str | None = None


class DevopsRunImageTag(BaseModel):
    dockerfile_path: str
    harbor_project: str
    artifact_name: str
    image_tag: str | None = None


class DevopsStageRunCreate(BaseModel):
    image_tags: list[DevopsRunImageTag]


class DevopsStageRunRead(DevopsStageRunCreate):
    id: int
    jenkins_item_name: str
    git_url: str
    git_branch: str
    jenkins_queue_id: int | None
    jenkins_build_number: int | None
    status: RunStatus
    jenkins_state: str | None
    error: str | None
    started_at: datetime | None
    finished_at: datetime | None