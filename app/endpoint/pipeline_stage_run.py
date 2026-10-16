from http import HTTPStatus

from fastapi import APIRouter

from app.kubeflow.run import kfp_run_service
from app.kubeflow.run.schema import MlmdComponentRunRead
from app.kserve.run import kserve_run_service
from app.kserve.run.schema import KserveRunDetailRead


stage_run_router = APIRouter(prefix="/api/pipeline/run", tags=["Pipeline Run: Stage Detail"])


@stage_run_router.get(
    "/mlops-kfp/{stage_run_id}",
    summary="Get Pipeline Run Detail (Mlops KFP Stage)",
    response_model=list[MlmdComponentRunRead],
    status_code=HTTPStatus.OK,
)
def get_mlops_kfp_run_detail(stage_run_id: int):
    return kfp_run_service.get_kfp_run_detail(id=stage_run_id)


@stage_run_router.get(
    "/mlops-serving/{stage_run_id}",
    summary="Get Pipeline Run Detail (Mlops Kserve Stage)",
    response_model=KserveRunDetailRead,
    status_code=HTTPStatus.OK,
)
def get_mlops_kserve_run_detail(stage_run_id: int):
    return kserve_run_service.get_kserve_run_detail(id=stage_run_id)