from app.core.enums import RunStatus
from app.kserve.run.model import MlopsServingStageRun
from app.kserve.run.schema import KserveRunInfo, MlopsServingStageRunDetailRead
from app.kserve.template.schema import MlopsServingStageRead


def to_run_model(run_info: KserveRunInfo, kserve_template: MlopsServingStageRead) -> MlopsServingStageRun:
    return MlopsServingStageRun(
        pipeline_run_id=run_info.id,
        k8s_namespace=kserve_template.k8s_namespace,
        k8s_service_account=kserve_template.k8s_service_account,
        status=RunStatus.PENDING,
    )


def to_run_schema(kserve_run_model: MlopsServingStageRun) -> MlopsServingStageRunDetailRead:
    return MlopsServingStageRunDetailRead(
        id=kserve_run_model.id,
        kserve_isvc_name=kserve_run_model.kserve_isvc_name,
        kserve_storage_uri=kserve_run_model.kserve_storage_uri,
        kserve_state=kserve_run_model.kserve_state,
        status=kserve_run_model.status,
        error=kserve_run_model.error,
        started_at=kserve_run_model.started_at,
        finished_at=kserve_run_model.finished_at,
    )