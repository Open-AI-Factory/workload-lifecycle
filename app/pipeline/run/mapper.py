from app.core.enums import RunStatus
from app.kubeflow.run.schema import KfpRunInfo
from app.pipeline.run.model import PipelineRun
from app.pipeline.run.schema import PipelineRunCreate, PipelineRunInfoRead


def to_run_model(run: PipelineRunCreate) -> PipelineRun:
    return PipelineRun(
        name=run.run_info.name,
        template_id=run.run_info.template_id,
        description=run.run_info.description,
        status=RunStatus.PENDING,
        run_type=run.run_info.run_type,
    )


def to_kfp_run_info_schema(run_model: PipelineRun) -> KfpRunInfo:
    return KfpRunInfo(
        id=run_model.id,
        template_id=run_model.template_id,
        name=run_model.name,
        description=run_model.description,
    )


def to_run_schema(run_model: PipelineRun) -> PipelineRunInfoRead:
    return PipelineRunInfoRead(
        id=run_model.id,
        name=run_model.name,
        template_id=run_model.template_id,
        description=run_model.description,
        run_type=run_model.run_type,
    )