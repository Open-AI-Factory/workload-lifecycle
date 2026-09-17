from http import HTTPStatus

from fastapi import APIRouter

from app.pipeline.run import pipeline_run_service
from app.pipeline.run.schema import PipelineRunCreate


template_router = APIRouter(prefix="/api/pipeline/run", tags=["Pipeline Run"])


@template_router.post(
    "",
    summary="Run Pipeline",
    # response_model=CreateUserResponse,
    status_code=HTTPStatus.CREATED,
)
def create_pipeline_template(request: PipelineRunCreate):
    return pipeline_run_service.create_run(request)