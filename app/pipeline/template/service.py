from app.pipeline.template import mapper
from app.pipeline.template.schema import PipelineTemplateCreate
from app.pipeline.template.repository import PipelineTemplateRepository
from app.pipeline.template.exception import DuplicateTemplateNameException
from app.kubeflow.template import kfp_template_service
from app.kubeflow.template.schema import TotalPipelineInfo


class PipelineTemplateService():
    def __init__(self, repo: PipelineTemplateRepository):
        self.repo = repo

        
    def create_template(self, template: PipelineTemplateCreate):
        # 템플릿 이름 중복 체크
        if self.repo.exists_by_name(name=template.pipeline_info.name):
            raise DuplicateTemplateNameException

        # DB create
        pipeline_version = 1
        template_model = self.repo.create(template=mapper.to_template_model(template, pipeline_version))

        # devops

        # mlops_kfp
        if template.mlops_kfp_stage is not None:
            kfp_pipeline_info = TotalPipelineInfo(
                id=template_model.id,
                version=pipeline_version,
                name=template.pipeline_info.name,
                description=template.pipeline_info.description,
            )
            kfp_template_service.create_kfp(pipeline_info=kfp_pipeline_info, kfp_stage=template.mlops_kfp_stage)

        # mlops_serving


    def create_template_version(self, template: PipelineTemplateCreate):
        pass


    def get_template_version(self):
        pass


    def delete_template(self):
        """템플릿 전체 삭제"""
        pass


    def delete_template_version(self):
        """템플릿 해당 버전 삭제"""
        pass