from app.core.enums import RunStatus
from app.jenkins.run.model import DevopsStageRun
from app.jenkins.run.schema import DevopsRunImageTag, DevopsRunInfo, DevopsStageRunCreate, DevopsStageRunRead
from app.jenkins.template.schema import DevopsStageRead


def to_run_model(run_info: DevopsRunInfo, devops_run: DevopsStageRunCreate, devops_template: DevopsStageRead) -> DevopsStageRun:
    # 템플릿 정보(item명, git) 스냅샷 함께 저장
    return DevopsStageRun(
        pipeline_run_id=run_info.id,
        jenkins_item_name=devops_template.jenkins_item_name,
        git_url=devops_template.git_url,
        git_branch=devops_template.git_branch,
        image_tags=[image_tag.model_dump() for image_tag in devops_run.image_tags],
        status=RunStatus.PENDING,
    )


def to_run_schema(devops_run_model: DevopsStageRun) -> DevopsStageRunRead:
    return DevopsStageRunRead(
        id=devops_run_model.id,
        image_tags=[DevopsRunImageTag.model_validate(image_tag) for image_tag in devops_run_model.image_tags],
        jenkins_item_name=devops_run_model.jenkins_item_name,
        git_url=devops_run_model.git_url,
        git_branch=devops_run_model.git_branch,
        jenkins_queue_id=devops_run_model.jenkins_queue_id,
        jenkins_build_number=devops_run_model.jenkins_build_number,
        status=devops_run_model.status,
        jenkins_state=devops_run_model.jenkins_state,
        error=devops_run_model.error,
        started_at=devops_run_model.started_at,
        finished_at=devops_run_model.finished_at,
    )
