from app.kserve.template.model import MlopsServingStage
from app.kserve.template.schema import KservePipelineInfo, MlopsServingStageCreate, MlopsServingStageRead


def to_stage_model(pipeline_info: KservePipelineInfo, serving_stage: MlopsServingStageCreate) -> MlopsServingStage:
    return MlopsServingStage(
        pipeline_template_id=pipeline_info.id,
        pipeline_name=pipeline_info.name,
        pipeline_version=pipeline_info.version,
        k8s_namespace=serving_stage.k8s_namespace,
        isvc_name=serving_stage.isvc_name,
        model_format=serving_stage.model_format,
        k8s_service_account=serving_stage.k8s_service_account,
        min_replicas=serving_stage.min_replicas,
        max_replicas=serving_stage.max_replicas,
        model_artifact_component_name=serving_stage.model_artifact_component_name,
        model_artifact_param_name=serving_stage.model_artifact_param_name,
    )


def to_stage_schema(serving_model: MlopsServingStage) -> MlopsServingStageRead:
    return MlopsServingStageRead(
        id=serving_model.id,
        isvc_name=serving_model.isvc_name,
        pipeline_version=serving_model.pipeline_version,
        k8s_namespace=serving_model.k8s_namespace,
        model_format=serving_model.model_format,
        k8s_service_account=serving_model.k8s_service_account,
        min_replicas=serving_model.min_replicas,
        max_replicas=serving_model.max_replicas,
        model_artifact_component_name=serving_model.model_artifact_component_name,
        model_artifact_param_name=serving_model.model_artifact_param_name,
    )