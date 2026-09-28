from .repository import PipelineRunRepositroy
from .service import PipelineRunService

pipeline_run_service = PipelineRunService(repo=PipelineRunRepositroy())