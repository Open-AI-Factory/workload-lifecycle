from app.pipeline.template.model import PipelineTemplate
from app.pipeline.template.schema import PipelineInfoRead, PipelineTemplateCreate
from app.jenkins.template.schema import DevopsPipelineInfo
from app.kubeflow.template.schema import KfpPipelineInfo
from app.kserve.template.schema import KservePipelineInfo


def to_template_model(template: PipelineTemplateCreate, version: int) -> PipelineTemplate:
    return PipelineTemplate(
        name=template.pipeline_info.name,
        version=version,
        description=template.pipeline_info.description,
    )


def to_devops_pipeline_info_schema(template_model: PipelineTemplate) -> DevopsPipelineInfo:
    return DevopsPipelineInfo(
        id=template_model.id,
        version=template_model.version,
        name=template_model.name,
        description=template_model.description,
    )


def to_kfp_pipeline_info_schema(template_model: PipelineTemplate) -> KfpPipelineInfo:
    return KfpPipelineInfo(
        id=template_model.id,
        version=template_model.version,
        name=template_model.name,
        description=template_model.description,
    )


def to_kserve_pipeline_info_schema(template_model: PipelineTemplate) -> KservePipelineInfo:
    return KservePipelineInfo(
            id=template_model.id,
            version=template_model.version,
            name=template_model.name,
            description=template_model.description,
        )


def to_template_schema(template_model: PipelineTemplate) -> PipelineInfoRead:
    return PipelineInfoRead(
        id=template_model.id,
        name=template_model.name,
        version=template_model.version,
        description=template_model.description,
        created_at=template_model.created_at,
    )