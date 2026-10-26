from pydantic import BaseModel


class DevopsPipelineInfo(BaseModel):
    id: int
    version: int
    name: str
    description: str | None = None


class DevopsImageCreate(BaseModel):
    dockerfile_path: str
    harbor_project: str
    artifact_name: str


class DevopsStageCreate(BaseModel):
    notebook_id: int
    git_branch: str
    images: list[DevopsImageCreate]


class DevopsStageRead(DevopsStageCreate):
    id: int
    jenkins_item_name: str
    git_url: str
