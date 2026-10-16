from app.core.enums import RunStatus
from app.kserve.run.model import MlopsServingStageRun
from app.kserve.run.schema import KserveRunDetailRead, KserveRunInfo, MlopsServingStageRunRead
from app.kserve.template.schema import MlopsServingStageRead


def to_run_model(run_info: KserveRunInfo, kserve_template: MlopsServingStageRead) -> MlopsServingStageRun:
    return MlopsServingStageRun(
        pipeline_run_id=run_info.id,
        isvc_name=kserve_template.isvc_name,
        model_format=kserve_template.model_format,
        min_replicas=kserve_template.min_replicas,
        max_replicas=kserve_template.max_replicas,
        k8s_namespace=kserve_template.k8s_namespace,
        k8s_service_account=kserve_template.k8s_service_account,
        status=RunStatus.PENDING,
    )


def to_run_schema(kserve_run_model: MlopsServingStageRun) -> MlopsServingStageRunRead:
    return MlopsServingStageRunRead(
        id=kserve_run_model.id,
        isvc_name=kserve_run_model.isvc_name,
        model_format=kserve_run_model.model_format,
        min_replicas=kserve_run_model.min_replicas,
        max_replicas=kserve_run_model.max_replicas,
        k8s_namespace=kserve_run_model.k8s_namespace,
        k8s_service_account=kserve_run_model.k8s_service_account,
        kserve_isvc_name=kserve_run_model.kserve_isvc_name,
        kserve_storage_uri=kserve_run_model.kserve_storage_uri,
        kserve_state=kserve_run_model.kserve_state,
        status=kserve_run_model.status,
        error=kserve_run_model.error,
        started_at=kserve_run_model.started_at,
        finished_at=kserve_run_model.finished_at,
    )


def to_run_detail_schema(data: dict) -> KserveRunDetailRead:
    isvc_status: dict = data.get("status", {})
    
    return KserveRunDetailRead(
        url=isvc_status.get("url"),
        internal_url=isvc_status.get("address", {}).get("url"),
        cluster_serving_runtime_name=isvc_status.get("clusterServingRuntimeName"),
        deployment_mode=isvc_status.get("deploymentMode"),
    )