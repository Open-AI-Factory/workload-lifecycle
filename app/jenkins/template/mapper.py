from app.jenkins.template.model import DevopsStage
from app.jenkins.template.schema import DevopsImageCreate, DevopsPipelineInfo, DevopsStageCreate, DevopsStageRead


def to_stage_model(pipeline_info: DevopsPipelineInfo, devops_stage: DevopsStageCreate, git_url: str) -> DevopsStage:
    return DevopsStage(
        pipeline_template_id=pipeline_info.id,
        pipeline_name=pipeline_info.name,
        pipeline_version=pipeline_info.version,
        notebook_id=devops_stage.notebook_id,
        git_url=git_url,
        git_branch=devops_stage.git_branch,
        images=[image.model_dump() for image in devops_stage.images],
    )


def to_stage_schema(devops_model: DevopsStage) -> DevopsStageRead:
    return DevopsStageRead(
        id=devops_model.id,
        notebook_id=devops_model.notebook_id,
        git_url=devops_model.git_url,
        git_branch=devops_model.git_branch,
        images=[DevopsImageCreate.model_validate(image) for image in devops_model.images],
        jenkins_item_name=devops_model.jenkins_item_name,
    )
