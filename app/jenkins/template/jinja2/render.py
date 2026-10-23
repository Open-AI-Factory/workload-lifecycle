import re

from jinja2 import Environment, PackageLoader, StrictUndefined

from app.core.config import config
from app.jenkins.template.schema import DevopsImageCreate, DevopsStageCreate

_env = Environment(
    loader=PackageLoader("app.jenkins.template", "jinja2"),
    trim_blocks=True,
    lstrip_blocks=True,
    # 템플릿 변수가 빠지면 빈 문자열로 렌더링되지 않고 바로 에러
    undefined=StrictUndefined,
)


# TODO: 사용자 git 연동 기능 추가될 경우 _GIT_SERVER 동적 생성 메서드 추가
_GIT_SERVER = {
    "base_url": config.GITLAB_URL,
    "jenkins_credentials_id": config.JENKINS_GITLAB_CREDENTIALS_ID,
    "ca_k8s_secret": config.GITLAB_CA_SECRET,
}
_HARBOR = {
    "registry": config.HARBOR_REGISTRY,
    "jenkins_credentials_id": config.JENKINS_HARBOR_CREDENTIALS_ID,
    "ca_k8s_secret": config.HARBOR_CA_SECRET,
}
_KANIKO_IMAGE = "gcr.io/kaniko-project/executor:debug"


def image_tag_param(harbor_project: str, artifact_name: str) -> str:
    """이미지별 태그를 받는 Jenkins 파라미터명 (Jenkins는 파라미터명 형식 제한이 없어 이미지명 그대로 사용)"""
    return f"tag_{harbor_project}/{artifact_name}"


def _container_name(artifact_name: str) -> str:
    # K8s 컨테이너명 규칙: 소문자·숫자·-, 63자 이하
    return ("kaniko-" + re.sub(r"[^a-z0-9-]", "-", artifact_name.lower()))[:63].rstrip("-")


def _to_image_vars(image: DevopsImageCreate) -> dict[str, str]:
    return {
        "stage_name": f"{image.harbor_project}/{image.artifact_name}",
        "container_name": _container_name(image.artifact_name),
        "dockerfile_path": image.dockerfile_path,
        "image": f"{_HARBOR['registry']}/{image.harbor_project}/{image.artifact_name}",
        "tag_param": image_tag_param(image.harbor_project, image.artifact_name),
    }


def render_config_xml(git_url: str, description: str, devops_stage: DevopsStageCreate) -> str:
    images = [_to_image_vars(image) for image in devops_stage.images]

    script = _env.get_template("pipeline.groovy.j2").render(
        tls_verify=config.ENV != "local",
        git_url=git_url,
        branch=devops_stage.branch,
        git_server=_GIT_SERVER,
        harbor=_HARBOR,
        kaniko_image=_KANIKO_IMAGE,
        images=images,
    )
    return _env.get_template("config.xml.j2").render(
        description=description,
        script=script,
        images=images,
    )
