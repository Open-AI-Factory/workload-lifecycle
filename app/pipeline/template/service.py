from app.core.db.transactional import transactional
from app.pipeline.template import mapper
from app.pipeline.template.model import PipelineTemplate
from app.pipeline.template.schema import PipelineInfoRead, PipelineTemplateCreate, PipelineTemplateRead
from app.pipeline.template.repository import PipelineTemplateRepository
from app.pipeline.template.exception import (
    DuplicateTemplateNameException,
    EmptyPipelineTemplateException,
    NotFoundTemplateException,
    MismatchTemplateNameException,
)
from app.jenkins.template import devops_template_service
from app.kubeflow.template import kfp_template_service
from app.kserve.template import kserve_template_service


class PipelineTemplateService:
    def __init__(self, repo: PipelineTemplateRepository):
        self.repo = repo


    def _validate_stage_templates(self, template: PipelineTemplateCreate):
        is_empty = True

        # devops
        if template.devops_stage is not None:
            devops_template_service.validate_template(pipeline_name=template.pipeline_info.name, devops_stage=template.devops_stage)
            is_empty = False

        # mlops_kfp
        if template.mlops_kfp_stage is not None:
            kfp_template_service.validate_template(pipeline_name=template.pipeline_info.name, kfp_stage=template.mlops_kfp_stage)
            is_empty = False

        # mlops_serving
        if template.mlops_serving_stage is not None:
            kserve_template_service.validate_template(pipeline_name=template.pipeline_info.name, serving_stage=template.mlops_serving_stage)
            is_empty = False

        if is_empty:
            raise EmptyPipelineTemplateException


    def _create_stage_templates(self, template: PipelineTemplateCreate, template_model: PipelineTemplate) -> PipelineTemplateRead:
        # devops
        devops_read = None
        if template.devops_stage is not None:
            devops_pipeline_info = mapper.to_devops_pipeline_info_schema(template_model)
            devops_read = devops_template_service.create_jenkins(pipeline_info=devops_pipeline_info, devops_stage=template.devops_stage)
        
        # mlops_kfp
        kfp_read = None
        if template.mlops_kfp_stage is not None:
            kfp_pipeline_info = mapper.to_kfp_pipeline_info_schema(template_model)
            if template_model.version == 1:
                kfp_read = kfp_template_service.create_kfp(pipeline_info=kfp_pipeline_info, kfp_stage=template.mlops_kfp_stage)
            else:
                kfp_read = kfp_template_service.create_kfp_version(pipeline_info=kfp_pipeline_info, kfp_stage=template.mlops_kfp_stage)

        # mlops_serving
        kserve_read = None
        if template.mlops_serving_stage is not None:
            kserve_pipeline_info = mapper.to_kserve_pipeline_info_schema(template_model)
            kserve_read = kserve_template_service.create_template(pipeline_info=kserve_pipeline_info, serving_stage=template.mlops_serving_stage)

        return PipelineTemplateRead(
            pipeline_info=mapper.to_template_schema(template_model),
            devops_stage=devops_read,
            mlops_kfp_stage=kfp_read,
            mlops_serving_stage=kserve_read,
        )


    def create_template(self, template: PipelineTemplateCreate) -> PipelineTemplateRead:
        """새 템플릿 생성"""

        # 템플릿 이름 중복 체크
        if self.repo.exists_by_name(name=template.pipeline_info.name):
            raise DuplicateTemplateNameException

        # stage별 validation
        self._validate_stage_templates(template)

        # DB create
        template_version = 1
        template_model = self.repo.create(template=mapper.to_template_model(template, template_version))

        return self._create_stage_templates(template, template_model)


    def create_template_version(self, template: PipelineTemplateCreate) -> PipelineTemplateRead:
        """템플릿 버전 생성"""

        latest_model = self.repo.get_latest_by_name(name=template.pipeline_info.name)
        if latest_model is None:
            raise NotFoundTemplateException

        # stage별 validation
        self._validate_stage_templates(template)

        # DB create
        template_version = latest_model.version + 1
        template_model = self.repo.create(template=mapper.to_template_model(template, template_version))

        return self._create_stage_templates(template, template_model)


    def get_templates(self) -> list[PipelineInfoRead]:
        """템플릿 목록 조회 (이름 기준 최신 버전)"""

        template_models = self.repo.get_latests()
        return [mapper.to_template_schema(model) for model in template_models]


    def get_template_versions(self, name: str) -> list[PipelineInfoRead]:
        """템플릿 버전 목록 조회 (특정 이름 내 버전)"""

        template_models = self.repo.get_versions_by_name(name=name)
        return [mapper.to_template_schema(model) for model in template_models]


    def get_template_version(self, id: int) -> PipelineTemplateRead:
        """템플릿 버전 상세 조회"""

        template_model = self.repo.get_version_by_id(id=id)
        if template_model is None:
            raise NotFoundTemplateException

        return PipelineTemplateRead(
            pipeline_info=mapper.to_template_schema(template_model),
            devops_stage=devops_template_service.get_jenkins_version(template_id=id),
            mlops_kfp_stage=kfp_template_service.get_kfp_version(template_id=id),
            mlops_serving_stage=kserve_template_service.get_kserve_version(template_id=id),
        )


    @transactional
    def delete_template(self, name: str) -> None:
        """템플릿 전체 삭제"""

        latest_model = self.repo.get_latest_by_name(name=name)
        if latest_model is None:
            raise NotFoundTemplateException

        # devops
        devops_template_service.delete_jenkins(pipeline_name=name)

        # mlops_kfp
        kfp_template_service.delete_kfp(pipeline_name=name)

        # mlops_serving
        kserve_template_service.delete_kserve(pipeline_name=name)

        self.repo.delete_by_name(name=name)


    @transactional
    def delete_template_version(self, name: str, id: int) -> None:
        """템플릿 해당 버전 삭제"""

        template_model = self.repo.get_version_by_id(id=id)
        if template_model is None:
            raise NotFoundTemplateException

        if name != template_model.name:
            raise MismatchTemplateNameException

        # devops
        devops_template_service.delete_jenkins_version(template_id=id)

        # mlops_kfp
        if self.repo.count_by_name(name=name) <= 1:
            kfp_template_service.delete_kfp(pipeline_name=name)
        else:
            kfp_template_service.delete_kfp_version(template_id=id)

        # mlops_serving
        kserve_template_service.delete_kserve_version(template_id=id)

        self.repo.delete_by_id(id=id)