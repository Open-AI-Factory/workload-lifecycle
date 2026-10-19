from sqlalchemy import func

from app.core.db import transactional, transactional_new
from app.core.enums import RunStatus
from app.kserve.client import KserveClient
from app.kserve.client_exception import KserveApiException, KserveConnectException
from app.kserve.run import mapper
from app.kserve.run.repository import KserveRunRepository
from app.kserve.run.schema import KserveRunDetailRead, KserveRunInfo, MlopsServingStageRunRead
from app.kserve.run.exception import NotFoundKserveRunException, NotFoundModelUriException
from app.kserve.template import kserve_template_service
from app.kubeflow.run import kfp_run_service


# isvc 실패를 나타내는 modelStatus enum (0.18 확인)
_MODEL_FAILED_TRANSITIONS = {"BlockedByFailedLoad", "InvalidSpec"}
_MODEL_FAILED_STATES = {"LoadFailed", "FailedToLoad"}


class KserveRunService():
    def __init__(self, repo: KserveRunRepository):
        self.repo = repo


    def validate_run(self):
        # run은 템플릿을 조회하여 사용하기 때문에 validation 없음
        ...


    def create_pending_kserve_run(self, run_info: KserveRunInfo):
        """Kserve 요청 없이 DB 정보만 생성"""

        kserve_template = kserve_template_service.get_kserve_version(template_id=run_info.template_id)
        if kserve_template is None:
            return None

        self.repo.create(mapper.to_run_model(run_info=run_info, kserve_template=kserve_template))


    def has_kserve_run(self, run_id: int) -> bool:
        """해당 pipeline run에 Kserve 스테이지가 존재하는지"""

        return self.repo.exists_by_pipeline_run_id(pipeline_run_id=run_id)


    def get_kserve_run(self, run_id: int) -> MlopsServingStageRunRead:
        """Kserve 실행 데이터 조회"""

        run_model = self.repo.get_by_pipeline_run_id(pipeline_run_id=run_id)
        if run_model is None:
            return None
        return mapper.to_run_schema(kserve_run_model=run_model)


    def get_kserve_run_detail(self, id: int) -> KserveRunDetailRead:
        """Kserve 실행 상세 조회"""

        kserve_run_model = self.repo.get_by_id(id=id)
        if kserve_run_model is None:
            raise NotFoundKserveRunException

        isvc = KserveClient().get_isvc(
            k8s_namespace=kserve_run_model.k8s_namespace,
            isvc_name=kserve_run_model.kserve_isvc_name,
        )
        return mapper.to_run_detail_schema(data=isvc)


    def _parse_run_status(self, isvc_data: dict) -> tuple[RunStatus, str]:
        """isvc status(conditions & modelStatus 체크) -> (RunStatus, 판단 근거가 된 실제 state)"""
        status = isvc_data.get("status", {})
        model_states = status.get("modelStatus", {})
        
        model_trans_status = model_states.get("transitionStatus")
        active_model_status = model_states.get("states", {}).get("activeModelState")

        # Ready condition이 True면 성공
        ready = next((c for c in status.get("conditions", []) if c.get("type") == "Ready"), None)
        if ready is not None and ready.get("status") == "True":
            return RunStatus.SUCCEEDED, active_model_status or "Ready"

        # modelStatus가 failed enum이면 실패
        if model_trans_status in _MODEL_FAILED_TRANSITIONS or active_model_status in _MODEL_FAILED_STATES:
            return RunStatus.FAILED, model_trans_status if model_trans_status in _MODEL_FAILED_TRANSITIONS else active_model_status

        # 그 외 (status 없음 / 프로비저닝 중) -> RUNNING
        return RunStatus.RUNNING, active_model_status or model_trans_status or "Unknown"


    @transactional_new
    def request_kserve_run(self, run_id: int, template_id: int) -> None:
        """Kserve isvc 생성/실행 요청 + 상태 업데이트 (celery run task)"""

        kserve_run_model = self.repo.get_by_pipeline_run_id(pipeline_run_id=run_id)
        kserve_template = kserve_template_service.get_kserve_version(template_id=template_id)

        # model uri 파싱 (KFP 결과) — get_kfp_run_detail의 component/output param명으로 uri 추출
        # TODO: model registry 기능 추가 후 대체 필요
        kfp_run = kfp_run_service.get_kfp_run(run_id=run_id)
        component_runs = kfp_run_service.get_kfp_run_detail(id=kfp_run.id)
        model_uri = next(
            (
                param.uri
                for component in component_runs
                if component.name == kserve_template.model_artifact_component_name
                for param in component.artifact_params
                if param.name == kserve_template.model_artifact_param_name
                and param.direction_type == "Output"
            ),
            None,
        )
        if model_uri is None:
            raise NotFoundModelUriException

        kserve_storage_uri = model_uri.replace("minio://", "s3://", 1)
        kserve_isvc_name = f"{kserve_template.isvc_name}-v{kserve_template.pipeline_version}"

        kserve_client = KserveClient()
        kserve_run_resp = kserve_client.create_or_patch_isvc(
            k8s_namespace=kserve_template.k8s_namespace,
            isvc_name=kserve_isvc_name,
            model_format=kserve_template.model_format,
            storage_uri=kserve_storage_uri,
            k8s_service_account=kserve_template.k8s_service_account,
            min_replicas=kserve_template.min_replicas,
            max_replicas=kserve_template.max_replicas,
        )

        # DB 업데이트 — 생성한 isvc 정보 기록 (실제 Ready 여부는 sync_kserve_run_status poll에서 동기화)
        kserve_run_model.kserve_isvc_name = kserve_isvc_name
        kserve_run_model.kserve_storage_uri = kserve_storage_uri

        _, kserve_state = self._parse_run_status(kserve_run_resp)
        kserve_run_model.status = RunStatus.RUNNING
        kserve_run_model.kserve_state = kserve_state
        kserve_run_model.started_at = func.now()


    @transactional_new
    def sync_kserve_run_status(self, run_id: int) -> RunStatus:
        """Kserve isvc 실제 상태 조회 -> DB 동기화 + RunStatus 반환 (celery poll task)"""

        kserve_run_model = self.repo.get_by_pipeline_run_id(pipeline_run_id=run_id)

        try:
            isvc = KserveClient().get_isvc(
                k8s_namespace=kserve_run_model.k8s_namespace,
                isvc_name=kserve_run_model.kserve_isvc_name,
            )
        except (KserveApiException, KserveConnectException) as e:
            kserve_run_model.status = RunStatus.FAILED
            kserve_run_model.error = str(e.message)
            kserve_run_model.finished_at = func.now()
            return RunStatus.FAILED

        status, kserve_state = self._parse_run_status(isvc)
        kserve_run_model.status = status
        kserve_run_model.kserve_state = kserve_state

        if status == RunStatus.FAILED:
            isvc_status = isvc.get("status", {})
            error_message = isvc_status.get("modelStatus", {}).get("lastFailureInfo", {}).get("message")
            if not error_message:
                failed_condition = next(
                    (
                        c
                        for c in isvc_status.get("conditions", [])
                        if c.get("status") == "False" and ("message" in c or "reason" in c)
                    ),
                    None,
                )
                if failed_condition is not None:
                    error_message = failed_condition.get("message") or failed_condition.get("reason")
            kserve_run_model.error = error_message
        if status in (RunStatus.SUCCEEDED, RunStatus.FAILED):
            kserve_run_model.finished_at = func.now()

        return status

