"""Notebook이 쓰는 Kubernetes 리소스(Kubeflow Notebook CR·Pod·PVC·Secret·ConfigMap) 호출.

PVC에는 Notebook CR의 ownerReference를 일부러 달지 않는다 (CR을 지워도 PVC는 삭제 정책에 따라 따로 정리).

규칙
- 이 클래스는 Kubernetes 호출만 한다. 재사용 가능 여부·소유자·사용 중 같은 판단은 resources.py와
  조회 결과 클래스(NotebookCR·NotebookPods·NotebookPvc·GitCredentialSecret)에서 한다.
- 조회(get_/read_/list_/exists_)는 값을 돌려준다. 단건 조회는 없으면 None, exists_는 bool.
- 명령(create_/delete_/set_/clear_)은 반환값이 없고 멱등이다. 이미 있으면(409)·이미 없으면(404) 조용히 넘어간다.
  결과(사라졌는지 등)는 호출한 쪽이 다음 주기에 조회로 확인한다.
- 모든 호출에 타임아웃(_REQUEST_TIMEOUT)을 건다. API 서버가 응답하지 않아도 reconcile 워커·API 요청이 무한정 멈추지 않게 한다.
- Kubernetes 오류는 NotebookApiException/NotebookConnectException으로 바꾼다(응답 본문은 노출하지 않음).
  예외: is_route_ready는 준비 여부 판정용이라 실패를 False로 돌려주고 원인(상태 코드)만 로그에 남긴다.
"""
import logging
from datetime import datetime, timezone
from functools import wraps
from typing import Callable, NamedTuple

from kubernetes import client as k8s_client, config as k8s_config
from kubernetes.client import V1ConfigMap, V1Endpoint
from kubernetes.client.exceptions import ApiException
from kubernetes.config.config_exception import ConfigException

from app.core.config import config
from app.notebook.k8s.exception import NotebookApiException, NotebookConnectException
from app.notebook.k8s.cr import STOP, NotebookCR
from app.notebook.gitlab.secret import GitCredentialSecret
from app.notebook.k8s.labels import NOTEBOOK_LABEL
from app.notebook.k8s.manifest import notebook_cr_manifest, notebook_prefix
from app.notebook.k8s.pods import NotebookPods
from app.notebook.notebook.spec import NotebookSpec
from app.notebook.volume.pvc import NotebookPvc


logger = logging.getLogger(__name__)


class _GroupVersionResource(NamedTuple):
    """CustomObjectsApi로 호출할 리소스 종류의 주소 (group/version/plural).
    CR 하나를 담는 NotebookCR(k8s/cr.py)과 달리, '어떤 종류를 부를지'만 나타낸다"""
    group: str
    version: str
    plural: str

    def kwargs(self, namespace: str, name: str | None = None) -> dict:
        """CustomObjectsApi 메서드에 넘길 키워드 인자. name을 생략하면 생성·목록용"""
        kwargs = {"group": self.group, "version": self.version, "namespace": namespace, "plural": self.plural}
        if name is not None:
            kwargs["name"] = name
        return kwargs


_NOTEBOOK_GVR = _GroupVersionResource("kubeflow.org", "v1", "notebooks")
_VIRTUAL_SERVICE_GVR = _GroupVersionResource("networking.istio.io", "v1beta1", "virtualservices")
# (연결, 읽기) 초. 읽기는 응답 전체가 아니라 데이터가 끊긴 시간 기준이다.
# 숫자 하나를 넘기면 kubernetes client가 전체 요청 시간으로 보므로 튜플로 둔다
_REQUEST_TIMEOUT = (config.NOTEBOOK_K8S_CONNECT_TIMEOUT, config.NOTEBOOK_K8S_READ_TIMEOUT)


def _wrap_notebook_error[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    # k8s 응답 본문(Secret·manifest 포함 가능)은 메시지로 노출하지 않고 원인(__cause__)으로만 연결한다.
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return func(*args, **kwargs)
        except (NotebookApiException, NotebookConnectException):
            raise
        except ConfigException as e:
            raise NotebookConnectException() from e
        except Exception as e:
            raise NotebookApiException() from e
    return wrapper


def _or_none(call, *args, **kwargs):
    """404면 None, 그 외 오류는 그대로 올린다."""
    try:
        return call(*args, **kwargs)
    except ApiException as e:
        if e.status == 404:
            return None
        raise


def _ignore_conflict(call, *args, **kwargs):
    """409(이미 있음)는 성공으로 본다. 생성 명령을 재시도해도 안전하게 한다."""
    try:
        call(*args, **kwargs)
    except ApiException as e:
        if e.status != 409:
            raise


type _RouteCheck = Callable[["NotebookClient", str, str], bool]


def _route_check_step(step: str) -> Callable[[_RouteCheck], _RouteCheck]:
    """is_route_ready 단계용. 판정용이라 조회 실패도 False(준비 안 됨)로 돌려주고, 단계와 원인을 로그에 남긴다
    (예: 403이면 WLM ServiceAccount 권한 부족 → notebook-role 적용 필요)"""
    def decorator(func: _RouteCheck) -> _RouteCheck:
        @wraps(func)
        def wrapper(self: "NotebookClient", ns: str, name: str) -> bool:
            try:
                return func(self, ns, name)
            except ApiException as e:
                logger.warning("notebook route check failed: %s/%s step=%s status=%s", ns, name, step, e.status)
                return False
            except Exception as e:
                logger.warning("notebook route check failed: %s/%s step=%s error=%s", ns, name, step, type(e).__name__)
                return False
        return wrapper
    return decorator


class NotebookClient:
    @_wrap_notebook_error
    def __init__(self):
        if config.ENV == "local":
            cfg = k8s_client.Configuration()
            cfg.host = config.K8S_HOST
            cfg.api_key = {"authorization": config.K8S_TOKEN}
            cfg.api_key_prefix = {"authorization": "Bearer"}
            cfg.verify_ssl = False
            api_client = k8s_client.ApiClient(cfg)
        else:
            k8s_config.load_incluster_config()
            api_client = k8s_client.ApiClient()
        self._custom = k8s_client.CustomObjectsApi(api_client)
        self._core = k8s_client.CoreV1Api(api_client)
        self._discovery = k8s_client.DiscoveryV1Api(api_client)


    @_wrap_notebook_error
    def get_notebook_cr(self, ns: str, name: str) -> NotebookCR | None:
        """Notebook CR 조회. 없으면 None"""
        raw = _or_none(self._custom.get_namespaced_custom_object, **_NOTEBOOK_GVR.kwargs(ns, name),
                       _request_timeout=_REQUEST_TIMEOUT)
        return None if raw is None else NotebookCR(raw)


    @_wrap_notebook_error
    def create_notebook_cr(self, ns: str, name: str, spec: NotebookSpec, git_image: str) -> None:
        """Notebook CR 생성. 이미 있으면 무시. PVC·Git Secret 준비는 호출 전에 끝나 있어야 한다"""
        _ignore_conflict(self._custom.create_namespaced_custom_object, **_NOTEBOOK_GVR.kwargs(ns),
                         body=notebook_cr_manifest(name, ns, spec, git_image), _request_timeout=_REQUEST_TIMEOUT)


    @_wrap_notebook_error
    def set_stop_annotation(self, ns: str, name: str) -> None:
        """[Notebook 중지] Notebook CR에 중지 annotation(kubeflow-resource-stopped=현재 시각)을 붙인다.
        Pod를 직접 끄지 않는다. annotation을 본 notebook-controller가 StatefulSet replicas를 0으로 줄여
        Pod가 정상 종료된다 (CR·Service·PVC는 유지). kubectl annotate notebook <name> kubeflow-resource-stopped=<시각>과 같음"""
        self._patch_stop(ns, name, datetime.now(timezone.utc).isoformat())


    @_wrap_notebook_error
    def clear_stop_annotation(self, ns: str, name: str) -> None:
        """[Notebook 재시작] Notebook CR의 중지 annotation을 지운다 (merge patch에 null).
        annotation이 사라지면 notebook-controller가 replicas를 1로 돌려 같은 PVC로 Pod를 다시 띄운다"""
        self._patch_stop(ns, name, None)


    def _patch_stop(self, ns: str, name: str, value: str | None) -> None:
        """중지 annotation 값을 merge patch로 바꾼다. None이면 annotation이 지워진다"""
        self._custom.patch_namespaced_custom_object(**_NOTEBOOK_GVR.kwargs(ns, name),
                                                    body={"metadata": {"annotations": {STOP: value}}},
                                                    _request_timeout=_REQUEST_TIMEOUT)


    @_wrap_notebook_error
    def delete_notebook_cr(self, ns: str, name: str) -> None:
        """Notebook CR 삭제. 이미 없으면 무시"""
        _or_none(self._custom.delete_namespaced_custom_object, **_NOTEBOOK_GVR.kwargs(ns, name),
                 body=k8s_client.V1DeleteOptions(propagation_policy="Foreground"), _request_timeout=_REQUEST_TIMEOUT)


    @_wrap_notebook_error
    def list_notebook_pods(self, ns: str, name: str) -> NotebookPods:
        """해당 Notebook의 Pod 목록 (종료 중인 Pod 포함)"""
        return NotebookPods(self._core.list_namespaced_pod(ns, label_selector=f"{NOTEBOOK_LABEL}={name}",
                                                           _request_timeout=_REQUEST_TIMEOUT).items)


    @_wrap_notebook_error
    def exists_notebook_pods(self, ns: str, name: str) -> bool:
        """해당 Notebook의 Pod가 하나라도 남아 있는지 (종료 중인 Pod 포함). 1개만 조회한다"""
        return bool(self._core.list_namespaced_pod(ns, label_selector=f"{NOTEBOOK_LABEL}={name}", limit=1,
                                                  _request_timeout=_REQUEST_TIMEOUT).items)


    @_wrap_notebook_error
    def force_delete_pods(self, ns: str, pod_names: list[str]) -> None:
        """Pod 종료 유예시간 0으로 삭제 (강제 삭제 전용). 이미 없으면 무시"""
        for pod_name in pod_names:
            _or_none(self._core.delete_namespaced_pod, pod_name, ns,
                     body=k8s_client.V1DeleteOptions(grace_period_seconds=0), _request_timeout=_REQUEST_TIMEOUT)


    def is_route_ready(self, ns: str, name: str) -> bool:
        """브라우저 접속 경로가 준비됐는지: Service → 준비된 엔드포인트 → Istio VirtualService 라우팅 순으로 확인.
        판정용이라 단계마다 조회 실패도 False로 돌려주고 원인만 로그에 남긴다 (_route_check_step)"""
        if not self._exists_service(ns, name):
            return False
        if not self._exists_ready_endpoint(ns, name):
            return False
        return self._exists_virtual_service_route(ns, name)


    @_route_check_step("service")
    def _exists_service(self, ns: str, name: str) -> bool:
        """notebook-controller가 만든 Service (이름은 Notebook 이름과 같음). 없으면 404 → False"""
        self._core.read_namespaced_service(name, ns, _request_timeout=_REQUEST_TIMEOUT)
        return True


    @_route_check_step("endpointslice")
    def _exists_ready_endpoint(self, ns: str, name: str) -> bool:
        """Service 뒤에 트래픽을 받을 준비가 된 Pod 엔드포인트가 있는지"""
        slices = self._discovery.list_namespaced_endpoint_slice(ns, label_selector=f"kubernetes.io/service-name={name}",
                                                                _request_timeout=_REQUEST_TIMEOUT).items
        return any(_is_endpoint_ready(endpoint) for endpoint_slice in slices for endpoint in endpoint_slice.endpoints or [])


    @_route_check_step("virtualservice")
    def _exists_virtual_service_route(self, ns: str, name: str) -> bool:
        """notebook-controller가 만든 VirtualService(notebook-{ns}-{name})가 /notebook/{ns}/{name}/ 경로를 라우팅하는지"""
        virtual_service = self._custom.get_namespaced_custom_object(**_VIRTUAL_SERVICE_GVR.kwargs(ns, f"notebook-{ns}-{name}"),
                                                                    _request_timeout=_REQUEST_TIMEOUT)
        return _routes_path(virtual_service, notebook_prefix(ns, name) + "/")


    @_wrap_notebook_error
    def read_pvc(self, ns: str, name: str) -> NotebookPvc | None:
        """PVC 조회. 없으면 None"""
        raw = _or_none(self._core.read_namespaced_persistent_volume_claim, name, ns, _request_timeout=_REQUEST_TIMEOUT)
        return None if raw is None else NotebookPvc(raw)


    @_wrap_notebook_error
    def list_wlm_pvcs(self, ns: str) -> list[NotebookPvc]:
        """WLM이 만든(NOTEBOOK_LABEL이 붙은) PVC 목록"""
        items = self._core.list_namespaced_persistent_volume_claim(ns, label_selector=NOTEBOOK_LABEL,
                                                                   _request_timeout=_REQUEST_TIMEOUT).items
        return [NotebookPvc(raw) for raw in items]


    @_wrap_notebook_error
    def notebook_pvc_names(self, ns: str) -> set[str]:
        """namespace의 Notebook CR(정지된 것 포함)이 참조하는 PVC 이름들"""
        crs = self._custom.list_namespaced_custom_object(**_NOTEBOOK_GVR.kwargs(ns),
                                                         _request_timeout=_REQUEST_TIMEOUT).get("items") or []
        return {name for raw in crs for name in NotebookCR(raw).pvc_names}


    @_wrap_notebook_error
    def mounted_pvc_names(self, ns: str) -> set[str]:
        """namespace의 Pod가 지금 마운트하고 있는 PVC 이름들 (WLM 외 Pod 포함)"""
        pods = self._core.list_namespaced_pod(ns, _request_timeout=_REQUEST_TIMEOUT).items
        return {volume.persistent_volume_claim.claim_name
                for pod in pods for volume in pod.spec.volumes or [] if volume.persistent_volume_claim}


    @_wrap_notebook_error
    def create_pvc(self, ns: str, body: dict) -> None:
        """PVC 생성. 이미 있으면 무시"""
        _ignore_conflict(self._core.create_namespaced_persistent_volume_claim, ns, body, _request_timeout=_REQUEST_TIMEOUT)


    @_wrap_notebook_error
    def delete_pvc(self, ns: str, name: str) -> None:
        """PVC 삭제 요청. 이미 없으면 무시. 보호 finalizer 때문에 바로 사라지지 않을 수 있다(조회로 확인)"""
        _or_none(self._core.delete_namespaced_persistent_volume_claim, name, ns, _request_timeout=_REQUEST_TIMEOUT)


    @_wrap_notebook_error
    def read_secret(self, ns: str, name: str) -> GitCredentialSecret | None:
        """Git 인증 Secret 조회. 없으면 None"""
        raw = _or_none(self._core.read_namespaced_secret, name, ns, _request_timeout=_REQUEST_TIMEOUT)
        return None if raw is None else GitCredentialSecret(raw)


    @_wrap_notebook_error
    def create_secret(self, ns: str, body: dict) -> None:
        """Secret 생성. 이미 있으면 409 그대로 오류 (토큰 값이 다른 Secret을 덮지 않기 위해 호출 쪽에서 판단)"""
        self._core.create_namespaced_secret(ns, body, _request_timeout=_REQUEST_TIMEOUT)


    @_wrap_notebook_error
    def delete_secret(self, ns: str, name: str) -> None:
        """Secret 삭제. 이미 없으면 무시"""
        _or_none(self._core.delete_namespaced_secret, name, ns, _request_timeout=_REQUEST_TIMEOUT)


    @_wrap_notebook_error
    def read_config_map(self, ns: str, name: str) -> V1ConfigMap:
        """ConfigMap 조회 (이미지 카탈로그용). 없으면 오류"""
        return self._core.read_namespaced_config_map(name, ns, _request_timeout=_REQUEST_TIMEOUT)


    @_wrap_notebook_error
    def list_config_maps(self, ns: str, label_selector: str) -> list[V1ConfigMap]:
        """label selector에 맞는 ConfigMap 목록 (이미지 카탈로그용)"""
        return self._core.list_namespaced_config_map(ns, label_selector=label_selector, _request_timeout=_REQUEST_TIMEOUT).items


def _is_endpoint_ready(endpoint: V1Endpoint) -> bool:
    if not endpoint.conditions:
        return False
    return bool(endpoint.conditions.ready)


def _routes_path(virtual_service: dict, path: str) -> bool:
    """VirtualService가 게이트웨이에 붙어 있고 path prefix를 라우팅하는지"""
    spec = virtual_service.get("spec", {})
    if not spec.get("gateways"):
        return False
    return any(match.get("uri", {}).get("prefix") == path for http in spec.get("http", []) for match in http.get("match", []))
