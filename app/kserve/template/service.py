import re

from app.core.db import transactional
from app.kserve.client import KserveClient
from app.kserve.template import mapper
from app.kserve.template.repository import KserveTemplateRepository
from app.kserve.template.schema import KservePipelineInfo, MlopsServingStageCreate, MlopsServingStageRead
from app.kserve.template.exception import KserveTemplateValidationException


class KserveTemplateService:
    def __init__(self, repo: KserveTemplateRepository):
        self.repo = repo


    def get_supported_model_formats(self) -> set[str]:
            return KserveClient().get_supported_model_formats()


    def validate_template(self, pipeline_name: str, serving_stage: MlopsServingStageCreate):
        isvc_name = serving_stage.isvc_name

        # 1. isvc명 validation
        # 1-1. 형식 - DNS-1035 (영문자 시작·영숫자 끝, 소문자 영숫자/하이픈) + 길이 max 50
        if not re.match(r"^[a-z]([a-z0-9-]{0,48}[a-z0-9])?$", isvc_name):
            raise KserveTemplateValidationException(f"Invalid isvc_name {isvc_name!r}")

        # 1-2. 다른 파이프라인과 이름 중복 불가
        if self.repo.get_one_by_isvc_name_in_other_pipeline(isvc_name=isvc_name, pipeline_name=pipeline_name) is not None:
            raise KserveTemplateValidationException(f"isvc_name {isvc_name!r} is already used by another pipeline")

        # 1-3. 같은 파이프라인의 기존 버전 이름 동일
        existing = self.repo.get_one_by_pipeline_name(pipeline_name=pipeline_name)
        if existing is not None and existing.isvc_name != isvc_name:
            raise KserveTemplateValidationException(f"isvc_name for pipeline {pipeline_name!r} must stay {existing.isvc_name!r}")

        # 2. model_format: 지원하는 포맷인지 (ClusterServingRuntime)
        if serving_stage.model_format not in self.get_supported_model_formats():
            raise KserveTemplateValidationException(f"Unsupported model_format: {serving_stage.model_format!r}")

        # 3. replicas: 음수 불가, min <= max
        min_r, max_r = serving_stage.min_replicas, serving_stage.max_replicas
        if min_r is not None and min_r < 0:
            raise KserveTemplateValidationException(f"min_replicas must be >= 0: {min_r}")
        if max_r is not None and max_r < 0:
            raise KserveTemplateValidationException(f"max_replicas must be >= 0: {max_r}")
        if min_r is not None and max_r is not None and min_r > max_r:
            raise KserveTemplateValidationException(f"min_replicas({min_r}) must be <= max_replicas({max_r})")


    @transactional
    def create_template(self, pipeline_info: KservePipelineInfo, serving_stage: MlopsServingStageCreate) -> MlopsServingStageRead:
        """Kserve 템플릿 (+버전) 생성"""

        serving_model = self.repo.create(mapper.to_stage_model(pipeline_info=pipeline_info, serving_stage=serving_stage))
        return mapper.to_stage_schema(serving_model=serving_model)


    def get_kserve_version(self, template_id: int) -> MlopsServingStageRead | None:
        serving_model = self.repo.get_by_pipeline_template_id(pipeline_template_id=template_id)
        if serving_model is None:
            return None

        return mapper.to_stage_schema(serving_model=serving_model)


    @transactional
    def delete_kserve(self, pipeline_name: str) -> None:
        """Kserve 모든 버전 삭제 (전체 삭제)"""
        self.repo.delete_by_pipeline_name(pipeline_name=pipeline_name)


    @transactional
    def delete_kserve_version(self, template_id: str) -> None:
        """Kserve 해당 버전 삭제"""
        self.repo.delete_by_pipeline_template_id(pipeline_template_id=template_id)