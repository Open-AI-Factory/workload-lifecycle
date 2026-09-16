from .service import PipelineTemplateService
from .repository import PipelineTemplateRepository

pipeline_template_service = PipelineTemplateService(repo=PipelineTemplateRepository())