from http import HTTPStatus

from fastapi import APIRouter, BackgroundTasks

from app.pipeline.run import pipeline_run_service
from app.pipeline.run.schema import PipelineRunCreate, PipelineRunInfoRead, PipelineRunRead


run_router = APIRouter(prefix="/api/pipeline/run", tags=["Pipeline Run"])


@run_router.post(
    "",
    summary="Run Pipeline",
    response_model=PipelineRunInfoRead,
    status_code=HTTPStatus.CREATED,
)
def create_pipeline_run(request: PipelineRunCreate, background_tasks: BackgroundTasks):
    run = pipeline_run_service.create_run(request)
    # 응답 후 동작
    background_tasks.add_task(pipeline_run_service.run_chain_background, run.id)
    return run


@run_router.get(
    "",
    summary="Get Pipeline Run List",
    response_model=list[PipelineRunInfoRead],
    status_code=HTTPStatus.OK,
)
def get_pipeline_runs():
    return pipeline_run_service.get_runs()


@run_router.get(
    "/{run_id}",
    summary="Get Pipeline Run Detail",
    response_model=PipelineRunRead,
    status_code=HTTPStatus.OK,
)
def get_pipeline_run(run_id: int):
    return pipeline_run_service.get_run(id=run_id)

