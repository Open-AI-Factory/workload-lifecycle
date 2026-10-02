from app.core.enums import RunStatus
from app.kubeflow.run.model import MlopsKfpStageRun
from app.kubeflow.run.schema import MlopsKfpStageRunCreate, KfpRunInfo, MlopsKfpStageRunRead


def to_run_model(run_info: KfpRunInfo, kfp_run: MlopsKfpStageRunCreate) -> MlopsKfpStageRun:
    return MlopsKfpStageRun(
        pipeline_run_id=run_info.id,
        k8s_service_account=kfp_run.k8s_service_account,
        image_tags=[t.model_dump() for t in kfp_run.image_tags],
        params=[p.model_dump() for p in kfp_run.pipeline_params],
        enable_caching=kfp_run.enable_caching,
        status=RunStatus.PENDING,
    )


def to_run_create_schema(kfp_run_model: MlopsKfpStageRun) -> MlopsKfpStageRunCreate:
    return MlopsKfpStageRunCreate(
        k8s_service_account=kfp_run_model.k8s_service_account,
        image_tags=kfp_run_model.image_tags,
        pipeline_params=kfp_run_model.params,
        enable_caching=kfp_run_model.enable_caching,
    )


def to_run_read_schema(kfp_run_model: MlopsKfpStageRun) -> MlopsKfpStageRunRead:
    return MlopsKfpStageRunRead(
        id=kfp_run_model.id,
        k8s_service_account=kfp_run_model.k8s_service_account,
        image_tags=kfp_run_model.image_tags,
        pipeline_params=kfp_run_model.params,
        enable_caching=kfp_run_model.enable_caching,
        status=kfp_run_model.status,
        kfp_state=kfp_run_model.kfp_state,
        error=kfp_run_model.error,
        started_at=kfp_run_model.started_at,
        finished_at=kfp_run_model.finished_at,
    )