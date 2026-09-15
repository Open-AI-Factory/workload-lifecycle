from app.pipeline.template.model import PipelineTemplate
from app.pipeline.template.schema import PipelineTemplateCreate


def to_template_model(pipeline_template: PipelineTemplateCreate, version: int) -> PipelineTemplate:
    return PipelineTemplate(
        name=pipeline_template.pipeline_info.name,
        version=version,
        description=pipeline_template.pipeline_info.description,
    )