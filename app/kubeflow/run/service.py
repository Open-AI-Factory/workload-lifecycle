from app.core.db import transactional_new
from app.core.enums import RunStatus
from app.kubeflow.run import mapper
from app.kubeflow.template import kfp_template_service
from app.kubeflow.template.schema import MlopsKfpStageRead
from app.kubeflow.client import KFPClient
from app.kubeflow.run.schema import KfpRunInfo, MlopsKfpStageRunCreate, MlopsKfpStageRunRead
from app.kubeflow.run.repositroy import KFPRunRepository
from app.kubeflow.template.exception import KFPApiException


# KFP RuntimeState -> wlm RunStatus
_KFP_STATE_TO_RUN_STATUS = {
    "PENDING": RunStatus.PENDING,
    "RUNNING": RunStatus.RUNNING,
    "SUCCEEDED": RunStatus.SUCCEEDED,
    "FAILED": RunStatus.FAILED,
    "CANCELING": RunStatus.RUNNING,
    "CANCELED": RunStatus.SUCCEEDED,
    "SKIPPED": RunStatus.SUCCEEDED,
    "PAUSED": RunStatus.RUNNING,
    "RUNTIME_STATE_UNSPECIFIED": RunStatus.PENDING,
}


class KFPRunService():
    def __init__(self, repo: KFPRunRepository):
        self.repo = repo


    def validate_run(self, run_info: KfpRunInfo, kfp_run: MlopsKfpStageRunCreate | None) -> str:
        kfp_template = kfp_template_service.get_kfp_version(template_id=run_info.template_id)

        if kfp_template is None and kfp_run is not None:
            raise ValueError()

        if kfp_template is not None and kfp_run is None:
            raise ValueError()

        if kfp_template is None and kfp_run is None:
            return None

        # 파라미터 validation


    def _get_experiment_name(self, namespace: str) -> str:
        return f"{namespace}-wlm-experiment"


    def _set_run_params(self, kfp_template: MlopsKfpStageRead, kfp_run: MlopsKfpStageRunCreate) -> dict:
        params = {param.name: param.value for param in kfp_run.pipeline_params}

        # 이미지 uri 추가 - 템플릿에 저장된 image_name + 요청받은 image_tag
        image_name_by_component = {c.name: c.image_name for c in kfp_template.components}
        for img in kfp_run.image_tags:
            image_name = image_name_by_component[img.component_name]
            params[f"{img.component_name}_image_uri"] = f"{image_name}:{img.image_tag}"
        return params


    def create_pending_kfp_run(self, run_info: KfpRunInfo, kfp_run: MlopsKfpStageRunCreate | None):
        """KFP 요청 없이 DB 정보만 생성"""

        if kfp_run is None:
            return None
        self.repo.create(mapper.to_run_model(run_info=run_info, kfp_run=kfp_run))


    def get_kfp_run(self, run_id: int) -> MlopsKfpStageRunRead | None:
        """KFP 실행 조회"""

        kfp_run_model = self.repo.get_by_pipeline_run_id(pipeline_run_id=run_id)
        if kfp_run_model is None:
            return None

        return mapper.to_run_read_schema(kfp_run_model=kfp_run_model)


    @transactional_new
    def request_kfp_run(self, run_id: int, template_id: int, run_name: str) -> None:
        """KFP 실행 요청 + 상태 업데이트 (celery run task) — 체인 인자는 json 직렬화 가능한 primitive"""

        kfp_run_model = self.repo.get_by_pipeline_run_id(pipeline_run_id=run_id)
        kfp_template = kfp_template_service.get_kfp_version(template_id=template_id)

        # 저장된 pending run으로 최종 KFP 실행 파라미터 구성
        run_params = self._set_run_params(kfp_template=kfp_template, kfp_run=mapper.to_run_create_schema(kfp_run_model))

        kfp_client = KFPClient(namespace=kfp_template.k8s_namespace)
        experiment_id = kfp_client.get_or_create_experiment(
            name=self._get_experiment_name(kfp_template.k8s_namespace)
        )
        kfp_run_resp = kfp_client.run_pipeline_version(
            experiment_id=experiment_id,
            run_name=run_name,
            kfp_pipeline_id=kfp_template.kfp_pipeline_id,
            kfp_version_id=kfp_template.kfp_pipeline_version_id,
            params=run_params,
            enable_caching=kfp_run_model.enable_caching,
            service_account=kfp_run_model.k8s_service_account,
        )

        # 실행 요청 성공 -> 응답의 실제 state로 DB 업데이트
        kfp_run_model.kfp_run_id = kfp_run_resp.run_id
        kfp_run_model.kfp_state = kfp_run_resp.state
        kfp_run_model.status = _KFP_STATE_TO_RUN_STATUS.get(kfp_run_resp.state, RunStatus.PENDING)


    @transactional_new
    def sync_kfp_run_status(self, run_id: int) -> RunStatus:
        """KFP 실제 상태 조회 -> DB 동기화 + RunStatus 반환 (celery poll task)"""

        kfp_run_model = self.repo.get_by_pipeline_run_id(pipeline_run_id=run_id)

        try:
            kfp_run_resp = KFPClient().get_run(kfp_run_id=kfp_run_model.kfp_run_id)
        except KFPApiException as e:
            kfp_run_model.status = RunStatus.FAILED
            kfp_run_model.error = str(e.message)
            return RunStatus.FAILED

        # DB 업데이트 (started_at/finished_at/error는 KFP 응답값 그대로, 미도달이면 None)
        status = _KFP_STATE_TO_RUN_STATUS.get(kfp_run_resp.state, RunStatus.PENDING)
        kfp_run_model.status = status
        kfp_run_model.kfp_state = kfp_run_resp.state
        kfp_run_model.started_at = kfp_run_resp.scheduled_at
        kfp_run_model.finished_at = kfp_run_resp.finished_at
        kfp_run_model.error = kfp_run_resp.error.message if kfp_run_resp.error else None

        return status