from functools import wraps
from typing import Callable

from kubernetes import client as k8s_client, config as k8s_config
from kubernetes.client.exceptions import ApiException
from kubernetes.config.config_exception import ConfigException

from app.core.config import config
from app.kserve.client_exception import KserveApiException, KserveConnectException


_KSERVE_GROUP = "serving.kserve.io"
_KSERVE_VERSION = "v1alpha1"  # ServingRuntime/ClusterServingRuntime 버전 (0.18 확인)
_CLUSTER_SERVING_RUNTIME_PLURAL = "clusterservingruntimes"


def _warp_kserve_error[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return func(*args, **kwargs)
        except ApiException as e:
            raise KserveApiException(str(e)) from e
        except ConfigException as e:
            raise KserveConnectException(str(e)) from e
        except Exception as e:
            raise KserveApiException(str(e)) from e
    return wrapper


class KserveClient:
    @_warp_kserve_error
    def __init__(self):
        if config.ENV == "local":
            cfg = k8s_client.Configuration()
            cfg.host = config.K8S_HOST
            cfg.api_key = {"authorization": config.K8S_TOKEN}
            cfg.api_key_prefix = {"authorization": "Bearer"}
            cfg.verify_ssl = False
            self._api = k8s_client.CustomObjectsApi(k8s_client.ApiClient(cfg))
        else:
            k8s_config.load_incluster_config()
            self._api = k8s_client.CustomObjectsApi()


    @_warp_kserve_error
    def get_supported_model_formats(self) -> set[str]:
        """기본 제공(ClusterServingRuntime)의 supportedModelFormats 이름 집합"""
        runtimes = self._api.list_cluster_custom_object(
            group=_KSERVE_GROUP,
            version=_KSERVE_VERSION,
            plural=_CLUSTER_SERVING_RUNTIME_PLURAL,
        )
        return {
            fmt["name"]
            for runtime in runtimes.get("items", [])
            for fmt in runtime.get("spec", {}).get("supportedModelFormats", [])
            if "name" in fmt
        }