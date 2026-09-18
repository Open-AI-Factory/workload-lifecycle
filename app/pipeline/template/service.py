from app.core.db.transactional import Transactional
from app.pipeline.template import mapper
from app.pipeline.template.model import PipelineTemplate
from app.pipeline.template.schema import PipelineInfoRead, PipelineTemplateCreate, PipelineTemplateRead
from app.pipeline.template.repository import PipelineTemplateRepository
from app.pipeline.template.exception import (
    DuplicateTemplateNameException,
    NotFoundTemplateException,
    InvalidRequestTemplateNameException,
    MismatchTemplateNameException,
)
from app.kubeflow.template import kfp_template_service
from app.kubeflow.template.schema import TotalPipelineInfo


class PipelineTemplateService():
    def __init__(self, repo: PipelineTemplateRepository):
        self.repo = repo


    def _validate_template_stages(self, template: PipelineTemplateCreate):
        # TODO: devops

        # mlops_kfp
        kfp_template_service.validate_template(pipeline_name=template.pipeline_info.name, kfp_stage=template.mlops_kfp_stage)

        # mlops_serving


    def _create_template_stages(self, template: PipelineTemplateCreate, template_model: PipelineTemplate) -> PipelineTemplateRead:
        # TODO: devops
        
        # mlops_kfp
        kfp_read = None
        if template.mlops_kfp_stage is not None:
            kfp_pipeline_info = TotalPipelineInfo(
                id=template_model.id,
                version=template_model.version,
                name=template.pipeline_info.name,
                description=template.pipeline_info.description,
            )
            if template_model.version == 1:
                kfp_read = kfp_template_service.create_kfp(pipeline_info=kfp_pipeline_info, kfp_stage=template.mlops_kfp_stage)
            else:
                kfp_read = kfp_template_service.create_kfp_version(pipeline_info=kfp_pipeline_info, kfp_stage=template.mlops_kfp_stage)

        # TODO: mlops_serving

        return PipelineTemplateRead(
            pipeline_info=mapper.to_template_schema(template_model),
            mlops_kfp_stage=kfp_read,
        )


    def create_template(self, template: PipelineTemplateCreate) -> PipelineTemplateRead:
        """새 템플릿 생성"""

        # 템플릿 이름 중복 체크
        if self.repo.exists_by_name(name=template.pipeline_info.name):
            raise DuplicateTemplateNameException

        # stage별 validation
        self._validate_template_stages(template)


        # DB create
        template_version = 1
        template_model = self.repo.create(template=mapper.to_template_model(template, template_version))

        return self._create_template_stages(template, template_model)


    def create_template_version(self, name: str, template: PipelineTemplateCreate) -> PipelineTemplateRead:
        """템플릿 버전 생성"""

        if name != template.pipeline_info.name:
            raise InvalidRequestTemplateNameException

        latest_model = self.repo.get_latest_by_name(name=name)
        if latest_model is None:
            raise NotFoundTemplateException

        if name != latest_model.name:
            raise MismatchTemplateNameException

        template_version = latest_model.version + 1
        template_model = self.repo.create(template=mapper.to_template_model(template, template_version))

        return self._create_template_stages(template, template_model)


    def get_templates(self) -> list[PipelineInfoRead]:
        """템플릿 목록 조회 (이름 기준 최신 버전)"""

        template_models = self.repo.get_latests()
        return [mapper.to_template_schema(model) for model in template_models]

        
    def get_template_versions(self, name: str) -> list[PipelineInfoRead]:
        """템플릿 버전 목록 조회 (특정 이름 내 버전)"""

        template_models = self.repo.get_versions_by_name(name=name)
        return [mapper.to_template_schema(model) for model in template_models]


    def get_template_version(self, name: str, id: int) -> PipelineTemplateRead:
        """템플릿 버전 상세 조회"""

        template_model = self.repo.get_version_by_id(id=id)
        if template_model is None:
            raise NotFoundTemplateException

        if name != template_model.name:
            raise MismatchTemplateNameException

        # TODO: devops

        # TODO: mlops_serving

        return PipelineTemplateRead(
            pipeline_info=mapper.to_template_schema(template_model),
            mlops_kfp_stage=kfp_template_service.get_kfp_version(template_id=id),
        )


    @Transactional()
    def delete_template(self, name: str) -> None:
        """템플릿 전체 삭제"""

        latest_model = self.repo.get_latest_by_name(name=name)
        if latest_model is None:
            raise NotFoundTemplateException

        # TODO: devops

        # mlops_kfp
        kfp_template_service.delete_kfp(pipeline_name=name)

        # TODO: mlops_serving

        self.repo.delete_by_name(name=name)


    @Transactional()
    def delete_template_version(self, name: str, id: int) -> None:
        """템플릿 해당 버전 삭제"""

        template_model = self.repo.get_version_by_id(id=id)
        if template_model is None:
            raise NotFoundTemplateException

        if name != template_model.name:
            raise MismatchTemplateNameException

        # TODO: devops

        # mlops_kfp
        if self.repo.count_by_name(name=name) <= 1:
            kfp_template_service.delete_kfp(pipeline_name=name)
        else:
            kfp_template_service.delete_kfp_version(template_id=id)

        # TODO: mlops_serving

        self.repo.delete_by_id(id=id)