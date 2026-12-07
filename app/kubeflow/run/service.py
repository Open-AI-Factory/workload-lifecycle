from datetime import datetime, timezone
from typing import Any

from ml_metadata.proto import metadata_store_pb2

from app.core.db import transactional_new
from app.core.enums import RunStatus
from app.core.config import config
from app.kubeflow.mlmd_client import MLMDClient
from app.kubeflow.run import mapper
from app.kubeflow.run.exception import NotFoundKFPRunException, InvalidKFPRunRequestException
from app.kubeflow.template import kfp_template_service
from app.kubeflow.template.schema import MlopsKfpStageRead
from app.kubeflow.kfp_client import KFPClient
from app.kubeflow.run.schema import KfpRunInfo, MlmdArtifactParameterRead, MlmdComponentRunRead, MlopsKfpStageRunCreate, MlopsKfpStageRunRead
from app.kubeflow.run.repositroy import KFPRunRepository
from app.kubeflow.client_exception import KFPApiException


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

_MLMD_TERMINAL_STATES = {"COMPLETE", "FAILED", "CACHED", "CANCELED"}


def _ms_to_iso(ms: int) -> str:
    if not ms:
        return ""
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).isoformat()


class KFPRunService:
    def __init__(self, repo: KFPRunRepository):
        self.repo = repo


    def validate_run(self, template_id: int, kfp_run: MlopsKfpStageRunCreate | None) -> None:
        kfp_template = kfp_template_service.get_kfp_version(template_id=template_id)

        if (kfp_template is None) != (kfp_run is None):
            raise InvalidKFPRunRequestException

        if kfp_template is None and kfp_run is None:
            return None

        # 1. image_tags, 템플릿 components 1:1 매칭
        component_names = {c.name for c in kfp_template.components}
        image_tag_component_names = {img.component_name for img in kfp_run.image_tags}

        if image_tag_component_names != component_names:
            raise InvalidKFPRunRequestException

        # 2. run 파라미터 이름이 템플릿에 존재 필수
        param_by_name = {p.name: p for p in kfp_template.params}
        run_param_names = {p.name for p in kfp_run.pipeline_params}

        if not run_param_names.issubset(param_by_name.keys()):
            raise InvalidKFPRunRequestException

        # 3. 기본값 없는 파라미터에 값 지정 필수
        required_param_names = {name for name, p in param_by_name.items() if p.default_value is None}
        if not required_param_names.issubset(run_param_names):
            raise InvalidKFPRunRequestException

        # 4. 파라미터 value의 타입이 템플릿 data_type과 맞는지
        for p in kfp_run.pipeline_params:
            if type(p.value).__name__ != param_by_name[p.name].data_type:
                raise InvalidKFPRunRequestException


    def _get_experiment_name(self, namespace: str) -> str:
        return f"{namespace}-wlm-experiment"


    def _set_run_params(self, kfp_template: MlopsKfpStageRead, kfp_run: MlopsKfpStageRunCreate) -> dict:
        params = {param.name: param.value for param in kfp_run.pipeline_params}

        # 이미지 uri 추가 - harbor host + 템플릿에 저장된 image_name ("project/artifact") + 요청받은 image_tag
        image_name_by_component = {c.name: c.image_name for c in kfp_template.components}
        for img in kfp_run.image_tags:
            image_name = image_name_by_component[img.component_name]
            params[f"{img.component_name}_image_uri"] = f"{config.HARBOR_REGISTRY}/{image_name}:{img.image_tag}"
        return params


    def create_pending_kfp_run(self, run_info: KfpRunInfo, kfp_run: MlopsKfpStageRunCreate | None):
        """KFP 요청 없이 DB 정보만 생성"""

        if kfp_run is None:
            return None

        kfp_template = kfp_template_service.get_kfp_version(template_id=run_info.template_id)
        self.repo.create(mapper.to_run_model(run_info=run_info, kfp_run=kfp_run, kfp_template=kfp_template))


    def has_kfp_run(self, run_id: int) -> bool:
        """해당 pipeline run에 KFP 스테이지가 존재하는지"""

        return self.repo.exists_by_pipeline_run_id(pipeline_run_id=run_id)


    def get_kfp_run(self, run_id: int) -> MlopsKfpStageRunRead | None:
        """KFP 실행 데이터 조회"""

        kfp_run_model = self.repo.get_by_pipeline_run_id(pipeline_run_id=run_id)
        if kfp_run_model is None:
            return None

        return mapper.to_run_read_schema(kfp_run_model=kfp_run_model)


    def _get_mlmd_display_name(self, entity: Any) -> str:
        # execution/artifact 공용. display_name 및 케밥 -> 스네이크 변환
        if "display_name" not in entity.custom_properties:
            return ""
        return entity.custom_properties["display_name"].string_value.replace("-", "_")


    def get_kfp_run_detail(self, id: int) -> list[MlmdComponentRunRead]:
        """KFP 실행 상세 조회 (컴포넌트별 상세) - MLMD SDK로 직접 조회 요청"""

        kfp_run_model = self.repo.get_by_id(id=id)
        if kfp_run_model is None:
            raise NotFoundKFPRunException

        if kfp_run_model.kfp_run_id is None or kfp_run_model.status == RunStatus.PENDING:
            return []

        mlmd_client = MLMDClient()
        # MLMD 컴포넌트 태스크 조회
        executions = mlmd_client.get_container_executions_by_kfp_run_id(kfp_run_id=kfp_run_model.kfp_run_id)
        
        # {execution.id: MlmdComponentRunRead} — created_at=생성시각, finished_at=terminal 상태일 때만 last_update
        component_runs: dict[int, MlmdComponentRunRead] = {}
        for e in executions:
            mlmd_state = metadata_store_pb2.Execution.State.Name(e.last_known_state)
            component_runs[e.id] = MlmdComponentRunRead(
                name=self._get_mlmd_display_name(e),
                status=mlmd_state,
                created_at=_ms_to_iso(e.create_time_since_epoch),
                finished_at=_ms_to_iso(e.last_update_time_since_epoch) if mlmd_state in _MLMD_TERMINAL_STATES else "",
            )

        # MLMD 컴포넌트 태스크별 artifact 파라미터 조회
        events = mlmd_client.get_events_by_execution_ids(list(component_runs.keys()))
        # MLMD artifact 파라미터 상세 조회
        artifacts = mlmd_client.get_artifacts_by_ids(list({ev.artifact_id for ev in events}))
        artifact_by_id = {a.id: a for a in artifacts}

        # event → artifact uri/타입 붙여 컴포넌트별 artifact_params 누적
        for ev in events:
            component = component_runs.get(ev.execution_id)
            artifact = artifact_by_id.get(ev.artifact_id)
            if component is None or artifact is None:
                continue
            component.artifact_params.append(
                MlmdArtifactParameterRead(
                    name=self._get_mlmd_display_name(artifact),
                    direction_type=metadata_store_pb2.Event.Type.Name(ev.type).capitalize(),
                    artifact_type=artifact.type.removeprefix("system."),
                    uri=artifact.uri,
                )
            )

        # created_at/finished_at은 위 component_runs 생성 시 execution 타임스탬프로 채움

        return list(component_runs.values())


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
        kfp_run_model.started_at = kfp_run_resp.scheduled_at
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

        # DB 업데이트
        status = _KFP_STATE_TO_RUN_STATUS.get(kfp_run_resp.state, RunStatus.PENDING)
        kfp_run_model.status = status
        kfp_run_model.kfp_state = kfp_run_resp.state
        if status in (RunStatus.SUCCEEDED, RunStatus.FAILED):
            kfp_run_model.finished_at = kfp_run_resp.finished_at
        kfp_run_model.error = kfp_run_resp.error.message if kfp_run_resp.error else None

        return status