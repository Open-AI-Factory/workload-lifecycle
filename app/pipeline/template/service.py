from app.pipeline.template.schema import PipelineTemplateCreate
from app.kubeflow.template import kfp_template_service
from app.kubeflow.template.schema import KfpPipelineInfo


class PipelineTemplateService():
    def create_template(self, request: PipelineTemplateCreate):
        pipeline_id = 1
        pipeline_version = 1

        # devops

        # mlops_kfp
        kfp_pipeline_info = KfpPipelineInfo(
            id=pipeline_id,
            version=pipeline_version,
            name=request.pipeline_info.name,
            description=request.pipeline_info.description,
        )
        kfp_template_service.create_kfp(pipeline_info=kfp_pipeline_info, kfp_stage=request.mlops_kfp_stage)

        # mlops_serving