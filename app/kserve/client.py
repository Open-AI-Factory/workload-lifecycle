from functools import wraps
from typing import Callable

from kubernetes import client as k8s_client, config as k8s_config
from kubernetes.client.exceptions import ApiException
from kubernetes.config.config_exception import ConfigException

from app.core.config import config
from app.kserve.client_exception import KserveApiException, KserveConnectException


_KSERVE_GROUP = "serving.kserve.io"
# (version, plural). ClusterServingRuntime은 v1alpha1, InferenceService는 v1beta1 (0.18 확인)
_CLUSTER_SERVING_RUNTIME = ("v1alpha1", "clusterservingruntimes")
_INFERENCE_SERVICE = ("v1beta1", "inferenceservices")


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
        
        version, plural = _CLUSTER_SERVING_RUNTIME
        runtimes = self._api.list_cluster_custom_object(
            group=_KSERVE_GROUP,
            version=version,
            plural=plural,
        )
        return {
            fmt["name"]
            for runtime in runtimes.get("items", [])
            for fmt in runtime.get("spec", {}).get("supportedModelFormats", [])
            if "name" in fmt
        }


    @_warp_kserve_error
    def create_or_patch_isvc(
        self,
        k8s_namespace: str,
        isvc_name: str,
        model_format: str,
        storage_uri: str,
        k8s_service_account: str,
        min_replicas: int | None = None,
        max_replicas: int | None = None,
    ) -> dict:
        """InferenceService 생성 또는 갱신 (조회 후 없으면 생성, 있으면 merge-patch)"""
        
        predictor_spec = {
            "serviceAccountName": k8s_service_account,
            "model": {
                "modelFormat": {"name": model_format},
                "storageUri": storage_uri,
            },
            "minReplicas": None if min_replicas is None else min_replicas,
            "maxReplicas": None if max_replicas is None else max_replicas,
        }

        version, plural = _INFERENCE_SERVICE
        body = {
            "apiVersion": f"{_KSERVE_GROUP}/{version}",
            "kind": "InferenceService",
            "metadata": {"name": isvc_name},
            "spec": {"predictor": predictor_spec},
        }

        existing = self._api.list_namespaced_custom_object(
            group=_KSERVE_GROUP,
            version=version,
            namespace=k8s_namespace,
            plural=plural,
            field_selector=f"metadata.name={isvc_name}",
        )

        if existing.get("items"):
            return self._api.patch_namespaced_custom_object(
                group=_KSERVE_GROUP,
                version=version,
                namespace=k8s_namespace,
                plural=plural,
                name=isvc_name,
                body=body,
            )
        return self._api.create_namespaced_custom_object(
            group=_KSERVE_GROUP,
            version=version,
            namespace=k8s_namespace,
            plural=plural,
            body=body,
        )


    @_warp_kserve_error
    def get_isvc(self, k8s_namespace: str, isvc_name: str) -> dict:
        """InferenceService 조회"""
        
        version, plural = _INFERENCE_SERVICE
        return self._api.get_namespaced_custom_object(
            group=_KSERVE_GROUP,
            version=version,
            plural=plural,
            namespace=k8s_namespace,
            name=isvc_name,
        )