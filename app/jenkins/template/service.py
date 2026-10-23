from app.core.db import transactional
from app.jenkins.client import JenkinsClient
from app.jenkins.template import mapper
from app.jenkins.template.jinja2 import render
from app.jenkins.template.repository import DevopsTemplateRepository
from app.jenkins.template.schema import DevopsPipelineInfo, DevopsStageCreate, DevopsStageRead
# from app.notebook.service import read


class DevopsTemplateService:
    def __init__(self, repo: DevopsTemplateRepository):
        self.repo = repo


    def validate_template(self):
        pass


    @transactional
    def create_jenkins(self, pipeline_info: DevopsPipelineInfo, devops_stage: DevopsStageCreate) -> DevopsStageRead:
        """Jenkins 템플릿 (+버전) 생성"""
        # TODO: item명 규칙 확정 필요
        jenkins_item_name = f"{pipeline_info.name}-v{pipeline_info.version}"
        # TODO: notebook_id로 repo url 조회
        git_url = ""

        # DB 저장
        devops_stage_model = self.repo.create(
            mapper.to_stage_model(pipeline_info=pipeline_info, devops_stage=devops_stage, git_url=git_url)
        )

        # Jenkins item 생성 (실패 시 예외로 DB 롤백)
        config_xml = render.render_config_xml(
            git_url=git_url,
            description=pipeline_info.description or "",
            devops_stage=devops_stage,
        )
        JenkinsClient.create_item(job_name=jenkins_item_name, config_xml=config_xml)

        # DB 업데이트
        devops_stage_model.jenkins_item_name = jenkins_item_name

        return mapper.to_stage_schema(devops_model=devops_stage_model)


    def get_jenkins_version(self, template_id: int) -> DevopsStageRead | None:
        devops_stage_model = self.repo.get_by_pipeline_template_id(pipeline_template_id=template_id)
        if devops_stage_model is None:
            return None

        return mapper.to_stage_schema(devops_model=devops_stage_model)


    @transactional
    def delete_jenkins(self, pipeline_name: str) -> None:
        """Jenkins 모든 버전 삭제 (전체 삭제)"""

        # Jenkins는 item 일괄 삭제 API가 없어 버전별로 삭제
        for devops_stage_model in self.repo.get_all_by_pipeline_name(pipeline_name=pipeline_name):
            JenkinsClient.delete_item(job_name=devops_stage_model.jenkins_item_name)

        self.repo.delete_by_pipeline_name(pipeline_name=pipeline_name)


    @transactional
    def delete_jenkins_version(self, template_id: int) -> None:
        """Jenkins 해당 버전 삭제"""

        devops_stage_model = self.repo.get_by_pipeline_template_id(pipeline_template_id=template_id)
        if devops_stage_model is None:
            return

        JenkinsClient.delete_item(job_name=devops_stage_model.jenkins_item_name)
        self.repo.delete_by_pipeline_template_id(pipeline_template_id=template_id)

