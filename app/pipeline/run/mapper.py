from app.core.enums import RunStatus
from app.jenkins.run.schema import DevopsRunInfo
from app.kserve.run.schema import KserveRunInfo
from app.kubeflow.run.schema import KfpRunInfo
from app.pipeline.run.model import PipelineRun
from app.pipeline.run.schema import PipelineRunCreate, PipelineRunInfoRead
from app.pipeline.template.schema import PipelineTemplateRead


def to_run_model(run: PipelineRunCreate, template: PipelineTemplateRead) -> PipelineRun:
    return PipelineRun(
        name=run.run_info.name,
        template_id=run.run_info.template_id,
        pipeline_name=template.pipeline_info.name,
        description=run.run_info.description,
        status=RunStatus.PENDING,
        run_type=run.run_info.run_type,
    )


def to_devops_run_info_schema(run_model: PipelineRun) -> DevopsRunInfo:
    return DevopsRunInfo(
        id=run_model.id,
        template_id=run_model.template_id,
        name=run_model.name,
        description=run_model.description,
    )


def to_kfp_run_info_schema(run_model: PipelineRun) -> KfpRunInfo:
    return KfpRunInfo(
        id=run_model.id,
        template_id=run_model.template_id,
        name=run_model.name,
        description=run_model.description,
    )


def to_kserve_run_info_schema(run_model: PipelineRun) -> KserveRunInfo:
    return KserveRunInfo(
        id=run_model.id,
        template_id=run_model.template_id,
        name=run_model.name,
        description=run_model.description,
    )


def to_run_schema(run_model: PipelineRun) -> PipelineRunInfoRead:
    return PipelineRunInfoRead(
        id=run_model.id,
        name=run_model.name,
        pipeline_name=run_model.pipeline_name,
        template_id=run_model.template_id,
        description=run_model.description,
        run_type=run_model.run_type,
        status=run_model.status,
        error=run_model.error,
        error_from=run_model.error_from,
        created_at=run_model.created_at,
        finished_at=run_model.finished_at,
    )