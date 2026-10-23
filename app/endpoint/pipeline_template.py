from http import HTTPStatus

from fastapi import APIRouter

from app.pipeline.template import pipeline_template_service
from app.pipeline.template.schema import (
    PipelineTemplateCreate,
    PipelineTemplateRead,
    PipelineInfoRead,
)
from app.pipeline.template.exception import InvalidRequestTemplateNameException
from app.pipeline.run import pipeline_run_service
from app.pipeline.run.exception import ConcurrentRunInProgressException


template_router = APIRouter(prefix="/api/pipeline/template", tags=["Pipeline Template"])


@template_router.post(
    "",
    summary="Create Pipeline Template",
    response_model=PipelineTemplateRead,
    status_code=HTTPStatus.CREATED,
)
def create_pipeline_template(request: PipelineTemplateCreate):
    return pipeline_template_service.create_template(template=request)


@template_router.post(
    "/{pipeline_name}/version",
    summary="Create Pipeline Template Version",
    response_model=PipelineTemplateRead,
    status_code=HTTPStatus.CREATED,
)
def create_pipeline_template_version(pipeline_name: str, request: PipelineTemplateCreate):
    if pipeline_name != request.pipeline_info.name:
        raise InvalidRequestTemplateNameException

    return pipeline_template_service.create_template_version(template=request)


@template_router.get(
    "",
    summary="Get Pipeline Template List",
    response_model=list[PipelineInfoRead],
    status_code=HTTPStatus.OK,
)
def get_pipeline_templates():
    return pipeline_template_service.get_templates()


@template_router.get(
    "/{pipeline_name}/version",
    summary="Get Pipeline Template Version List",
    response_model=list[PipelineInfoRead],
    status_code=HTTPStatus.OK,
)
def get_pipeline_templates(pipeline_name: str):
    return pipeline_template_service.get_template_versions(name=pipeline_name)


@template_router.get(
    "/{pipeline_name}/version/{template_id}",
    summary="Get Pipeline Template Detail",
    response_model=PipelineTemplateRead,
    status_code=HTTPStatus.OK,
)
def get_pipeline_template(pipeline_name: str, template_id: int):
    template = pipeline_template_service.get_template_version(id=template_id)
    if pipeline_name != template.pipeline_info.name:
        raise InvalidRequestTemplateNameException

    return template


@template_router.delete(
    "/{pipeline_name}",
    summary="Delete Pipeline Template",
    status_code=HTTPStatus.NO_CONTENT,
)
def delete_pipeline_template(pipeline_name: str):
    if pipeline_run_service.exists_running_pipeline(pipeline_name=pipeline_name):
        raise ConcurrentRunInProgressException
    pipeline_template_service.delete_template(name=pipeline_name)


@template_router.delete(
    "/{pipeline_name}/version/{template_id}",
    summary="Delete Pipeline Template Version",
    status_code=HTTPStatus.NO_CONTENT,
)
def delete_pipeline_template_version(pipeline_name: str, template_id: int):
    if pipeline_run_service.exists_running_pipeline_version(template_id=template_id):
        raise ConcurrentRunInProgressException
    pipeline_template_service.delete_template_version(name=pipeline_name, id=template_id)