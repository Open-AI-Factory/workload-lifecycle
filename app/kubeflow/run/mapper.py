from app.core.enums import RunStatus
from app.kubeflow.run.model import MlopsKfpStageRun
from app.kubeflow.run.schema import MlopsKfpStageRunCreate, KfpRunInfo, MlopsKfpStageRunRead
from app.kubeflow.template.schema import MlopsKfpStageRead


def to_run_model(run_info: KfpRunInfo, kfp_run: MlopsKfpStageRunCreate, kfp_template: MlopsKfpStageRead) -> MlopsKfpStageRun:
    # 템플릿 정보(image_name, params) 스냅샷 함께 저장
    image_name_by_component = {c.name: c.image_name for c in kfp_template.components}
    param_by_name = {p.name: p for p in kfp_template.params}

    _image_tags = [
        {
            "component_name": t.component_name,
            "image_tag": t.image_tag,
            "image_name": image_name_by_component[t.component_name],
        }
        for t in kfp_run.image_tags
    ]
    _params = [
        {
            "name": p.name,
            "value": p.value,
            "data_type": param_by_name[p.name].data_type,
            "default_value": param_by_name[p.name].default_value,
        }
        for p in kfp_run.pipeline_params
    ]

    return MlopsKfpStageRun(
        pipeline_run_id=run_info.id,
        k8s_service_account=kfp_run.k8s_service_account,
        image_tags=_image_tags,
        params=_params,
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
        kfp_run_id=kfp_run_model.kfp_run_id,
        error=kfp_run_model.error,
        started_at=kfp_run_model.started_at,
        finished_at=kfp_run_model.finished_at,
    )