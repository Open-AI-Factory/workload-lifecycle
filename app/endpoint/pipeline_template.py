from http import HTTPStatus

from fastapi import APIRouter

from app.pipeline.template import pipeline_template_service
from app.pipeline.template.schema import PipelineTemplateCreate


template_router = APIRouter(prefix="/api/pipeline/template", tags=["Pipeline Template"])


@template_router.post(
    "",
    summary="Create Pipeline Template",
    # response_model=CreateUserResponse,
    status_code=HTTPStatus.CREATED,
)
def create_pipeline_template(request: PipelineTemplateCreate):
    return pipeline_template_service.create_template(request=request)