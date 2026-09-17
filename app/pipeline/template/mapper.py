from app.pipeline.template.model import PipelineTemplate
from app.pipeline.template.schema import PipelineInfoRead, PipelineTemplateCreate


def to_template_model(template: PipelineTemplateCreate, version: int) -> PipelineTemplate:
    return PipelineTemplate(
        name=template.pipeline_info.name,
        version=version,
        description=template.pipeline_info.description,
    )


def to_template_schema(template_model: PipelineTemplate) -> PipelineInfoRead:
    return PipelineInfoRead(
        id=template_model.id,
        name=template_model.name,
        version=template_model.version,
        description=template_model.description,
        created_at=template_model.created_at,
    )