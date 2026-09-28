from app.kubeflow.run import mapper
from app.kubeflow.template import kfp_template_service
from app.kubeflow.template.schema import MlopsKfpStageRead
from app.kubeflow.client import KFPClient
from app.kubeflow.run.schema import KfpRunInfo, MlopsKfpStageRunCreate
from app.kubeflow.run.repositroy import KFPRunRepository


class KFPRunService():
    def __init__(self, repo: KFPRunRepository):
        self.repo = repo


    def validate_run(self):
        pass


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


    def create_pending_run(self, run_info: KfpRunInfo, kfp_run: MlopsKfpStageRunCreate | None):
        """KFP 요청 없이 DB 정보만 생성"""

        if kfp_run is None:
            return None
        self.repo.create(mapper.to_run_model(run_info=run_info, kfp_run=kfp_run))


    def request_run(self):
        """KFP 요청"""
        pass


    def poll_run_status(self):
        """KFP 요청 후 진행 상태 파싱"""
        pass


    def create_run(self, run_info: KfpRunInfo, kfp_run: MlopsKfpStageRunCreate | None) -> str:
        kfp_template = kfp_template_service.get_kfp_version(template_id=run_info.template_id)

        if kfp_template is None and kfp_run is not None:
            raise ValueError()

        if kfp_template is not None and kfp_run is None:
            raise ValueError()

        if kfp_template is None and kfp_run is None:
            return None

        # 파라미터 validation

        # DB 저장
        kfp_run_model = self.repo.create(mapper.to_run_model(run_info=run_info, kfp_run=kfp_run))

        # 파이프라인 실행
        kfp_client = KFPClient(namespace=kfp_template.k8s_namespace)
        experiment_id = kfp_client.get_or_create_experiment(name=self._get_experiment_name(kfp_template.k8s_namespace))
        kfp_run_id = kfp_client.run_pipeline_version(
            experiment_id=experiment_id,
            run_name=run_info.name,
            kfp_pipeline_id=kfp_template.kfp_pipeline_id,
            kfp_version_id=kfp_template.kfp_pipeline_version_id,
            params=self._set_run_params(kfp_template=kfp_template, kfp_run=kfp_run),
            enable_caching=kfp_run.enable_caching,
            service_account=kfp_run.k8s_service_account,
        )

        # DB 업데이트
        kfp_run_model.kfp_run_id = kfp_run_id

        return kfp_run_id


    def get_run(self):
        pass