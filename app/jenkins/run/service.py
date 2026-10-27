from datetime import datetime, timezone

from app.core.db import transactional, transactional_new
from app.core.enums import RunStatus
from app.jenkins.client import JenkinsClient
from app.jenkins.client_exception import JenkinsApiException
from app.jenkins.run import mapper
from app.jenkins.run.repository import DevopsRunRepository
from app.jenkins.run.schema import DevopsRunInfo, DevopsStageRunCreate, DevopsStageRunRead
from app.jenkins.template import devops_template_service
from app.jenkins.template.jinja2 import render


def _from_epoch_millis(millis: int) -> datetime:
    return datetime.fromtimestamp(millis / 1000, tz=timezone.utc)


class DevopsRunService:
    def __init__(self, repo: DevopsRunRepository):
        self.repo = repo


    def validate_run(self, template_id: int, devops_run: DevopsStageRunCreate) -> None:
        # TODO
        # image_tags - 템플릿 image 키:값 동일한지 확인
        pass


    @transactional
    def create_pending_jenkins_run(self, run_info: DevopsRunInfo, devops_run: DevopsStageRunCreate | None):
        """Jenkins 요청 없이 DB 정보만 생성"""

        if devops_run is None:
            return None

        devops_template = devops_template_service.get_jenkins_version(template_id=run_info.template_id)
        self.repo.create(
            mapper.to_run_model(run_info=run_info, devops_run=devops_run, devops_template=devops_template)
        )


    def has_jenkins_run(self, run_id: int) -> bool:
        """해당 pipeline run에 devops 스테이지가 존재하는지"""

        return self.repo.exists_by_pipeline_run_id(pipeline_run_id=run_id)


    def get_jenkins_run(self, run_id: int) -> DevopsStageRunRead | None:
        """Jenkins 실행 데이터 조회"""

        devops_run_model = self.repo.get_by_pipeline_run_id(pipeline_run_id=run_id)
        if devops_run_model is None:
            return None

        return mapper.to_run_schema(devops_run_model=devops_run_model)


    def get_jenkins_run_detail(self, id: int):
        pass


    @transactional_new
    def request_jenkins_run(self, run_id: int) -> None:
        """Jenkins 빌드 요청 + queue id 저장 (celery run task) — 체인 인자는 json 직렬화 가능한 primitive"""

        devops_run_model = self.repo.get_by_pipeline_run_id(pipeline_run_id=run_id)

        # 태그가 빈 이미지는 파라미터에서 제외 -> job 기본값('') 사용, 파이프라인 when 조건으로 빌드 건너뜀
        params = {
            render.image_tag_param(image_tag["harbor_project"], image_tag["artifact_name"]): image_tag["image_tag"]
            for image_tag in devops_run_model.image_tags
            if image_tag.get("image_tag")
        }
        queue_id = JenkinsClient.build_item(item_name=devops_run_model.jenkins_item_name, params=params)

        devops_run_model.jenkins_queue_id = queue_id
        devops_run_model.jenkins_state = "QUEUED"
        devops_run_model.status = RunStatus.PENDING


    @transactional_new
    def sync_jenkins_run_status(self, run_id: int) -> RunStatus:
        """Jenkins 실제 상태 조회 -> DB 동기화 + RunStatus 반환 (celery poll task)"""

        devops_run_model = self.repo.get_by_pipeline_run_id(pipeline_run_id=run_id)

        try:
            # 1. 빌드 생성 전 (queue 대기)
            if devops_run_model.jenkins_build_number is None:
                queue_item = JenkinsClient.get_queue_item(queue_id=devops_run_model.jenkins_queue_id)
                # TODO: 큐를 떠난 지 5분 지나 404 -> 최근 빌드에서 queueId로 빌드 번호 찾기
                if queue_item is None:
                    raise JenkinsApiException(f"Jenkins queue item not found: {devops_run_model.jenkins_queue_id}")

                if queue_item.get("cancelled"):
                    devops_run_model.status = RunStatus.FAILED
                    devops_run_model.jenkins_state = "CANCELLED"
                    devops_run_model.error = "Jenkins build cancelled in queue"
                    return RunStatus.FAILED

                executable = queue_item.get("executable")
                if executable is None:
                    # 아직 대기 중 (또는 큐를 떠났지만 빌드 할당 전)
                    return RunStatus.PENDING

                devops_run_model.jenkins_build_number = executable["number"]

            # 2. 빌드 조회
            build = JenkinsClient.get_build(
                item_name=devops_run_model.jenkins_item_name,
                build_number=devops_run_model.jenkins_build_number,
            )
        except JenkinsApiException as e:
            devops_run_model.status = RunStatus.FAILED
            devops_run_model.error = str(e.message)
            return RunStatus.FAILED

        if devops_run_model.started_at is None:
            devops_run_model.started_at = _from_epoch_millis(build["timestamp"])

        # 빌드 진행 중
        if build["building"]:
            devops_run_model.status = RunStatus.RUNNING
            devops_run_model.jenkins_state = "BUILDING"
            return RunStatus.RUNNING

        # 빌드 종료
        jenkins_state = build["result"]
        status = RunStatus.SUCCEEDED if jenkins_state == "SUCCESS" else RunStatus.FAILED
        devops_run_model.status = status
        devops_run_model.jenkins_state = jenkins_state
        devops_run_model.finished_at = _from_epoch_millis(build["timestamp"] + build["duration"])
        if status == RunStatus.FAILED:
            devops_run_model.error = f"Jenkins build result: {jenkins_state}"

        return status
