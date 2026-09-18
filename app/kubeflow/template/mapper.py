from app.kubeflow.template.model import MlopsKfpComponent, MlopsKfpStage
from app.kubeflow.template.schema import (
    KfpComponentCreate,
    KfpComponentRead,
    MlopsKfpStageCreate,
    MlopsKfpStageRead,
    TotalPipelineInfo,
)


def _to_component_model(component: KfpComponentCreate) -> MlopsKfpComponent:
    return MlopsKfpComponent(
        name=component.name,
        image_name=component.image_name,
        params=[p.model_dump() for p in component.params],
        artifact_params=[ap.model_dump() for ap in component.artifact_params],
        command=component.command,
        arguments=[a.model_dump() for a in component.arguments],
        cpu=component.cpu,
        cpu_limit=component.cpu_limit,
        mem=component.mem,
        mem_limit=component.mem_limit,
        gpu=component.gpu_limit,
        step_order=component.step_order,
    )


def to_stage_model(pipeline_info: TotalPipelineInfo, kfp_stage: MlopsKfpStageCreate, kfp_pipeline_id: str | None = None) -> MlopsKfpStage:
    return MlopsKfpStage(
        pipeline_template_id=pipeline_info.id,
        pipeline_name=pipeline_info.name,
        k8s_namespace=kfp_stage.k8s_namespace,
        kfp_pipeline_id=kfp_pipeline_id,
        params=[p.model_dump() for p in kfp_stage.params],
        components=[_to_component_model(c) for c in kfp_stage.components],
    )


def _to_component_schema(component: MlopsKfpComponent) -> KfpComponentRead:
    return KfpComponentRead(
        id=component.id,
        name=component.name,
        image_name=component.image_name,
        params=component.params or [],
        artifact_params=component.artifact_params or [],
        command=component.command,
        arguments=component.arguments or [],
        step_order=component.step_order,
        cpu=component.cpu,
        cpu_limit=component.cpu_limit,
        mem=component.mem,
        mem_limit=component.mem_limit,
        gpu_limit=component.gpu,
    )


def to_stage_schema(stage: MlopsKfpStage) -> MlopsKfpStageRead:
    return MlopsKfpStageRead(
        id=stage.id,
        k8s_namespace=stage.k8s_namespace,
        params=stage.params or [],
        components=[_to_component_schema(c) for c in stage.components],
        kfp_pipeline_id=stage.kfp_pipeline_id,
        kfp_pipeline_version_id=stage.kfp_pipeline_version_id,
    )