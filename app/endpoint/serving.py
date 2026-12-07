from http import HTTPStatus

from fastapi import APIRouter

from app.kserve.template import kserve_template_service


serving_router = APIRouter(prefix="/api/serving", tags=["Model Serving"])


@serving_router.get(
    "/model-formats",
    summary="Get Supported Kserve Model Formats",
    response_model=set[str],
    status_code=HTTPStatus.OK,
)
def get_supported_model_formats():
    return kserve_template_service.get_supported_model_formats()