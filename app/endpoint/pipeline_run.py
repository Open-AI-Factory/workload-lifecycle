from http import HTTPStatus

from fastapi import APIRouter, BackgroundTasks

from app.pipeline.run import pipeline_run_service
from app.pipeline.run.schema import PipelineRunCreate, PipelineRunInfoRead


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