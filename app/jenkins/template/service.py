import re

from app.core.config import config
from app.core.db import transactional
from app.jenkins.client import JenkinsClient
from app.jenkins.template import mapper
from app.jenkins.template.exception import DevopsTemplateValidationException
from app.jenkins.template.jinja2 import render
from app.jenkins.template.repository import DevopsTemplateRepository
from app.jenkins.template.schema import DevopsPipelineInfo, DevopsStageCreate, DevopsStageRead
from app.endpoint.notebook import detail as get_notebook

class DevopsTemplateService:
    def __init__(self, repo: DevopsTemplateRepository):
        self.repo = repo


    def validate_template(self, pipeline_name: str, devops_stage: DevopsStageCreate):
        # 0. 파이프라인명 validation - Jenkins item명({pipeline_name}-v{version})에 쓰여 Jenkins checkGoodName 규칙을 따름
        # (빈 값, 제어문자, ?*/\%!@#$^&|<>[]:; 불가 / ".", "..", 끝 "." 규칙은 "-v{version}" 접미사로 항상 만족)
        if not pipeline_name or re.search(r"[\x00-\x1f\x7f-\x9f?*/\\%!@#$^&|<>\[\]:;]", pipeline_name):
            raise DevopsTemplateValidationException(f"Invalid pipeline name: {pipeline_name!r}")

        # 1. Docker 이미지 validation
        if not devops_stage.images:
            raise DevopsTemplateValidationException("images must not be empty")

        image_names = set()
        for image in devops_stage.images:
            # 1-1. harbor_project 형식 - Harbor UI 규칙 (서버 API는 형식 검사 없음)
            if not re.match(r"^[a-z0-9]+(?:[._-][a-z0-9]+)*$", image.harbor_project):
                raise DevopsTemplateValidationException(f"Invalid harbor_project: {image.harbor_project!r}")

            # 1-2. artifact_name 형식 - Docker 이미지명 path-component를 /로 연결 (distribution/reference 문법)
            if not re.match(r"^[a-z0-9]+(?:(?:[._]|__|-+)[a-z0-9]+)*(?:/[a-z0-9]+(?:(?:[._]|__|-+)[a-z0-9]+)*)*$", image.artifact_name):
                raise DevopsTemplateValidationException(f"Invalid artifact_name: {image.artifact_name!r}")

            # 1-3. 레지스트리 포함 전체 이미지명 길이 - max 255
            full_name = f"{config.HARBOR_REGISTRY}/{image.harbor_project}/{image.artifact_name}"
            if len(full_name) > 255:
                raise DevopsTemplateValidationException(f"Image name too long (max 255): {full_name!r}")

            # 1-4. 같은 이미지 중복 불가 (push 대상, 태그 파라미터명 충돌)
            image_name = f"{image.harbor_project}/{image.artifact_name}"
            if image_name in image_names:
                raise DevopsTemplateValidationException(f"Duplicate image: {image_name!r}")
            image_names.add(image_name)

            # 1-5. dockerfile_path: 허용 문자 (Groovy/셸 문자열에 그대로 들어감), 상대 경로, 상위 디렉터리 이동 불가
            path = image.dockerfile_path
            if not re.match(r"^[A-Za-z0-9._/-]+$", path) or path.startswith("/") or ".." in path.split("/"):
                raise DevopsTemplateValidationException(f"Invalid dockerfile_path: {path!r}")

        # 2. branch validation - git ref 규칙 + Groovy 작은따옴표 문자열을 깨는 ' 불가
        branch = devops_stage.git_branch
        if (
            not branch
            or re.search(r"[\x00-\x20\x7f~^:?*\[\\']", branch)
            or ".." in branch
            or "@{" in branch
            or "//" in branch
            or branch.startswith(("-", "/", "."))
            or branch.endswith(("/", ".", ".lock"))
        ):
            raise DevopsTemplateValidationException(f"Invalid branch: {branch!r}")

        # 3. notebook 및 git repo 존재
        try:
            notebook_data = get_notebook(notebook_id=devops_stage.notebook_id)
        except Exception as e:
            raise DevopsTemplateValidationException(f"Cannot get source Notebook ({devops_stage.notebook_id}): {str(e)}") from e

        if not notebook_data.get("gitUrl"):
            raise DevopsTemplateValidationException(f"Cannot get git url from Notebook ({devops_stage.notebook_id})")


    @transactional
    def create_jenkins(self, pipeline_info: DevopsPipelineInfo, devops_stage: DevopsStageCreate) -> DevopsStageRead:
        """Jenkins 템플릿 (+버전) 생성"""
        
        # notebook_id로 repo url 조회
        notebook_data = get_notebook(notebook_id=devops_stage.notebook_id)
        git_url = notebook_data.get("gitUrl", "")

        # DB 저장
        devops_stage_model = self.repo.create(
            mapper.to_stage_model(pipeline_info=pipeline_info, devops_stage=devops_stage, git_url=git_url)
        )

        # Jenkins item 생성 (실패 시 예외로 DB 롤백)
        jenkins_item_name = f"{pipeline_info.name}-v{pipeline_info.version}"
        config_xml = render.render_config_xml(
            git_url=git_url,
            description=pipeline_info.description or "",
            devops_stage=devops_stage,
        )
        JenkinsClient.create_item(item_name=jenkins_item_name, config_xml=config_xml)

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
            JenkinsClient.delete_item(item_name=devops_stage_model.jenkins_item_name)

        self.repo.delete_by_pipeline_name(pipeline_name=pipeline_name)


    @transactional
    def delete_jenkins_version(self, template_id: int) -> None:
        """Jenkins 해당 버전 삭제"""

        devops_stage_model = self.repo.get_by_pipeline_template_id(pipeline_template_id=template_id)
        if devops_stage_model is None:
            return

        JenkinsClient.delete_item(item_name=devops_stage_model.jenkins_item_name)
        self.repo.delete_by_pipeline_template_id(pipeline_template_id=template_id)

