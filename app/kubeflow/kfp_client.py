import contextlib
import importlib.util
import io
from functools import wraps
from typing import Callable

from kfp import Client
from kfp.client.set_volume_credentials import ServiceAccountTokenVolumeCredentials
from kfp.compiler import Compiler
from kfp_server_api import V2beta1Run
from kfp_server_api.exceptions import ApiException

from app.core.config import config
from app.kubeflow import _dex_auth
from app.kubeflow.client_exception import KFPApiException
from app.kubeflow.template.exception import KFPComplileSourceDSLException


def _wrap_kfp_error[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return func(*args, **kwargs)
        except ApiException as e:
            raise KFPApiException(str(e)) from e
        except Exception as e:
            raise KFPApiException(str(e)) from e
    return wrapper


class KFPClient:
    @_wrap_kfp_error
    def __init__(self, namespace: str | None = None):
        self._namespace = namespace
        self.host = f"http://{config.KFP_HOST}:{config.KFP_PORT}"

        is_local = config.ENV == "local"
        self._client = Client(
            host=self.host if config.KFP_PATH is None else f"{self.host}{config.KFP_PATH}",
            namespace=namespace,
            credentials=None if is_local else ServiceAccountTokenVolumeCredentials(),
            cookies=_dex_auth.get_dex_session_cookies(
                api_url=self.host,
                username=config.DEX_USERNAME,
                password=config.DEX_PASSWORD
            ) if is_local else None,
        )


    @staticmethod
    def compile_pipeline(code_path: str, package_path: str, pipeline_func_name: str) -> None:
        if not code_path.endswith(".py") or not package_path.endswith((".yaml", ".yml")):
            raise KFPComplileSourceDSLException(f"path에 파일명과 확장자가 존재해야 합니다.")

        spec = importlib.util.spec_from_file_location("_module_spec_name", code_path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        if not hasattr(module, pipeline_func_name):
            raise KFPComplileSourceDSLException(f"파이프라인 함수({pipeline_func_name})를 찾을 수 없습니다: {code_path}")

        pipeline_func = getattr(module, pipeline_func_name)

        captured_output = io.StringIO()
        try:
            with contextlib.redirect_stdout(captured_output):
                Compiler().compile(pipeline_func=pipeline_func, package_path=package_path)
        except Exception as e:
            raise KFPComplileSourceDSLException(f"{e}\n{captured_output.getvalue()}") from e


    @_wrap_kfp_error
    def register_pipeline(self, pipeline_name: str, description: str, package_path: str) -> str:
        response = self._client.upload_pipeline(
            pipeline_package_path=package_path,
            pipeline_name=pipeline_name,
            description=description,
            namespace=self._namespace,
        )
        return response.pipeline_id


    @_wrap_kfp_error
    def get_latest_pipeline_version_id(self, kfp_pipeline_id: str) -> str:
        response = self._client.list_pipeline_versions(pipeline_id=kfp_pipeline_id)
        return response.pipeline_versions[0].pipeline_version_id


    @_wrap_kfp_error
    def register_pipeline_version(
        self, pipeline_id: str, version_name: str, description: str, package_path: str
    ) -> str:
        response = self._client.upload_pipeline_version(
            pipeline_package_path=package_path,
            pipeline_version_name=version_name,
            pipeline_id=pipeline_id,
            description=description,
        )
        return response.pipeline_version_id


    @_wrap_kfp_error
    def delete_pipeline(self, kfp_pipeline_id: str):
        # self._client.delete_pipeline(pipeline_id=kfp_pipeline_id)
        self._client._pipelines_api.pipeline_service_delete_pipeline(pipeline_id=kfp_pipeline_id, cascade=True)



    @_wrap_kfp_error
    def delete_pipeline_version(self, kfp_pipeline_id: str, kfp_pipeline_version_id: str):
        self._client.delete_pipeline_version(pipeline_id=kfp_pipeline_id, pipeline_version_id=kfp_pipeline_version_id)


    @_wrap_kfp_error
    def get_or_create_experiment(self, name: str) -> str:
        # create_experiment는 내부적으로 이름으로 먼저 조회하고 없을 때만 생성하는 get-or-create
        experiment = self._client.create_experiment(name=name, namespace=self._namespace)
        return experiment.experiment_id


    @_wrap_kfp_error
    def run_pipeline_version(
        self,
        experiment_id: str,
        run_name: str,
        kfp_pipeline_id: str,
        kfp_version_id: str,
        params: dict,
        enable_caching: bool,
        service_account: str | None = None,
    ) -> V2beta1Run:
        return self._client.run_pipeline(
            experiment_id=experiment_id,
            job_name=run_name,
            pipeline_id=kfp_pipeline_id,
            version_id=kfp_version_id,
            params=params,
            enable_caching=enable_caching,
            service_account=service_account,
        )


    @_wrap_kfp_error
    def get_run(self, kfp_run_id: str) -> V2beta1Run:
        # get_run은 run_id 전역 조회라 namespace 무시됨
        return self._client.get_run(run_id=kfp_run_id)