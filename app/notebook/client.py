"""Kubeflow v1 Notebook adapter; PVCs intentionally have no Notebook ownerReference.

규칙
- 이 클래스는 Kubernetes 호출만 한다. 재사용 가능 여부·라벨·사용 중 같은 판단은 app/notebook/resources.py에서 한다.
- 조회(get_/read_/list_/exists_)는 값을 돌려준다. 단건 조회는 없으면 None, exists_는 bool.
- 명령(create_/delete_/set_/clear_)은 반환값이 없고 멱등이다. 이미 있으면(409)·이미 없으면(404) 조용히 넘어간다.
  결과(사라졌는지 등)는 호출한 쪽이 다음 주기에 조회로 확인한다.
- Kubernetes 오류는 NotebookApiException/NotebookConnectException으로 바꾼다(응답 본문은 노출하지 않음).
  예외: is_route_ready는 준비 여부 판정용이라 실패를 False로 돌려주고 원인(상태 코드)만 로그에 남긴다.
"""
import logging
from datetime import datetime, timezone
from functools import wraps
from typing import Callable, NamedTuple

from kubernetes import client as k8s_client, config as k8s_config
from kubernetes.client.exceptions import ApiException
from kubernetes.config.config_exception import ConfigException

from app.core.config import config
from app.notebook.client_exception import NotebookApiException, NotebookConnectException
from app.notebook.cr import STOP, NotebookCR
from app.notebook.enums import Ide, VolumeKind
from app.notebook.git_secret import GitCredentialSecret
from app.notebook.labels import NOTEBOOK_LABEL
from app.notebook.pods import NotebookPods
from app.notebook.pvc import NotebookPvc


logger = logging.getLogger(__name__)



class _GroupVersionResource(NamedTuple):
    """CustomObjectsApi로 호출할 리소스 종류의 주소 (group/version/plural).
    CR 하나를 담는 NotebookCR(cr.py)과 달리, '어떤 종류를 부를지'만 나타낸다"""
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
_TIMEOUT = 10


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


def manifest(name, namespace, spec, git_image):
    resources = spec["resources"]
    requests = {"cpu": str(resources["cpu"]), "memory": f'{resources["memoryGi"]}Gi'}
    limits = {"cpu": str(resources.get("cpuLimit") or resources["cpu"]),
              "memory": f'{resources.get("memoryLimitGi") or resources["memoryGi"]}Gi'}
    if resources["gpu"]:
        requests["nvidia.com/gpu"] = limits["nvidia.com/gpu"] = str(resources["gpu"])
    volumes = [{"name": v["name"], "persistentVolumeClaim": {"claimName": v["name"]}} for v in spec["volumes"]]
    mounts = [{"name": v["name"], "mountPath": v["mountPath"], "readOnly": v["accessMode"] == "ReadOnlyMany"} for v in spec["volumes"]]
    pod = {"automountServiceAccountToken": False,
           "securityContext": {"fsGroup": 100},
           "containers": [{"name": name, "image": spec["image"],
                           "ports": [{"containerPort": 8888, "name": "notebook-port"}],
                           "env": [{"name": "NB_PREFIX", "value": f"/notebook/{namespace}/{name}"}],
                           "resources": {"requests": requests, "limits": limits}, "volumeMounts": mounts}],
           "volumes": volumes}
    if resources["sharedMemory"]:
        volumes.append({"name": "shm", "emptyDir": {"medium": "Memory", "sizeLimit": f'{resources["memoryGi"]}Gi'}})
        mounts.append({"name": "shm", "mountPath": "/dev/shm"})
    git = spec.get("git")
    if git:
        workspace = next(v for v in spec["volumes"] if v["kind"] == VolumeKind.WORKSPACE)
        # Clone into a temporary directory then rename. Restart preserves existing work.
        script = '''set -eu
target="/workspace/$GIT_DIRECTORY"
if [ -d "$target/.git" ]; then
  if [ -n "${WLM_GIT_AUTHOR_NAME:-}" ]; then
    git -C "$target" config --local user.name "$WLM_GIT_AUTHOR_NAME"
    git -C "$target" config --local user.email "$WLM_GIT_AUTHOR_EMAIL"
  fi
  exit 0
fi
if [ -e "$target" ]; then echo GIT_DESTINATION_NOT_EMPTY >&2; exit 1; fi
temp=$(mktemp -d /workspace/.clone-XXXXXX)
trap 'rm -rf "$temp"' EXIT
git clone --quiet -- "$GIT_URL" "$temp" >/dev/null 2>&1 || { echo GIT_CLONE_FAILED >&2; exit 1; }
git -C "$temp" checkout --quiet "$GIT_REF" >/dev/null 2>&1 || { echo GIT_REF_NOT_FOUND >&2; exit 1; }
mv "$temp" "$target"
if [ -n "${WLM_GIT_AUTHOR_NAME:-}" ]; then
  git -C "$target" config --local user.name "$WLM_GIT_AUTHOR_NAME"
  git -C "$target" config --local user.email "$WLM_GIT_AUTHOR_EMAIL"
fi
'''
        env = [{"name": "GIT_URL", "value": git["repositoryUrl"]},
               {"name": "GIT_REF", "value": git["ref"]},
               {"name": "GIT_DIRECTORY", "value": git["directory"]},
               {"name": "GIT_TERMINAL_PROMPT", "value": "0"}]
        author = spec.get("gitAuthor")
        if author:
            env.extend([{"name": "WLM_GIT_AUTHOR_NAME", "value": author["name"]},
                        {"name": "WLM_GIT_AUTHOR_EMAIL", "value": author["email"]}])
        git_mounts = [{"name": workspace["name"], "mountPath": "/workspace"}]
        if git.get("credentialSecret"):
            volumes.append({"name": "git-auth", "secret": {"secretName": git["credentialSecret"], "defaultMode": 360}})
            git_mounts.append({"name": "git-auth", "mountPath": "/git-auth", "readOnly": True})
            script = 'export GIT_ASKPASS=/git-auth/askpass\n' + script
            if git.get("pushEnabled"):
                mounts.append({"name": "git-auth", "mountPath": "/git-auth", "readOnly": True})
                pod["containers"][0]["env"].extend([
                    {"name": "GIT_ASKPASS", "value": "/git-auth/askpass"},
                    {"name": "GIT_TERMINAL_PROMPT", "value": "0"}])
        # Disable certificate verification for Git HTTPS, regardless of environment.
        script = 'export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=http.sslVerify GIT_CONFIG_VALUE_0=false\n' + script
        pod["containers"][0]["env"].extend([
            {"name": "GIT_CONFIG_COUNT", "value": "1"},
            {"name": "GIT_CONFIG_KEY_0", "value": "http.sslVerify"},
            {"name": "GIT_CONFIG_VALUE_0", "value": "false"}])
        pod["initContainers"] = [{"name": "git-clone", "image": git_image,
                                  "command": ["/bin/sh", "-c", script], "env": env,
                                  "volumeMounts": git_mounts,
                                  "securityContext": {"runAsUser": 1000, "runAsGroup": 100, "allowPrivilegeEscalation": False}}]
    annotations = {}
    if spec["ide"] in {Ide.VSCODE, Ide.RSTUDIO}:
        annotations["notebooks.kubeflow.org/http-rewrite-uri"] = "/"
    if spec["ide"] == Ide.RSTUDIO:
        import json
        annotations["notebooks.kubeflow.org/http-headers-request-set"] = json.dumps({"X-RStudio-Root-Path": f"/notebook/{namespace}/{name}/"})
    return {"apiVersion": "kubeflow.org/v1", "kind": "Notebook",
            "metadata": {"name": name, "namespace": namespace, "labels": {NOTEBOOK_LABEL: name}, "annotations": annotations},
            "spec": {"template": {"metadata": {"labels": {NOTEBOOK_LABEL: name}}, "spec": pod}}}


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


    # ───────── Notebook CR ─────────

    @_wrap_notebook_error
    def get_notebook_cr(self, ns: str, name: str) -> NotebookCR | None:
        """Notebook CR 조회. 없으면 None"""
        raw = _or_none(self._custom.get_namespaced_custom_object, **_NOTEBOOK_GVR.kwargs(ns, name))
        return None if raw is None else NotebookCR(raw)


    @_wrap_notebook_error
    def create_notebook_cr(self, ns: str, name: str, spec: dict, git_image: str) -> None:
        """Notebook CR 생성. 이미 있으면 무시. PVC·Git Secret 준비는 호출 전에 끝나 있어야 한다"""
        _ignore_conflict(self._custom.create_namespaced_custom_object, **_NOTEBOOK_GVR.kwargs(ns),
                         body=manifest(name, ns, spec, git_image))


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


    def _patch_stop(self, ns, name, value):
        self._custom.patch_namespaced_custom_object(**_NOTEBOOK_GVR.kwargs(ns, name),
                                                    body={"metadata": {"annotations": {STOP: value}}})


    @_wrap_notebook_error
    def delete_notebook_cr(self, ns: str, name: str) -> None:
        """Notebook CR 삭제. 이미 없으면 무시"""
        _or_none(self._custom.delete_namespaced_custom_object, **_NOTEBOOK_GVR.kwargs(ns, name),
                 body=k8s_client.V1DeleteOptions(propagation_policy="Foreground"))


    @_wrap_notebook_error
    def list_notebook_pods(self, ns: str, name: str) -> NotebookPods:
        """해당 Notebook의 Pod 목록 (종료 중인 Pod 포함)"""
        return NotebookPods(self._core.list_namespaced_pod(ns, label_selector=f"{NOTEBOOK_LABEL}={name}").items)


    @_wrap_notebook_error
    def exists_notebook_pods(self, ns: str, name: str) -> bool:
        """해당 Notebook의 Pod가 하나라도 남아 있는지 (종료 중인 Pod 포함). 1개만 조회한다"""
        return bool(self._core.list_namespaced_pod(ns, label_selector=f"{NOTEBOOK_LABEL}={name}", limit=1).items)


    @_wrap_notebook_error
    def force_delete_pods(self, ns: str, pod_names: list[str]) -> None:
        """Pod 종료 유예시간 0으로 삭제 (강제 삭제 전용). 이미 없으면 무시"""
        for pod_name in pod_names:
            _or_none(self._core.delete_namespaced_pod, pod_name, ns,
                     body=k8s_client.V1DeleteOptions(grace_period_seconds=0))


    def is_route_ready(self, ns: str, name: str) -> bool:
        """Service 엔드포인트와 Istio VirtualService 라우팅 준비 여부.
        판정용이라 조회 실패도 False(준비 안 됨)로 돌려주되, 어느 단계에서 왜 실패했는지 로그에 남긴다
        (예: 403이면 WLM ServiceAccount 권한 부족 → notebook-role 적용 필요)"""
        step = "service"
        try:
            self._core.read_namespaced_service(name, ns, _request_timeout=_TIMEOUT)
            step = "endpointslice"
            slices = self._discovery.list_namespaced_endpoint_slice(ns,
                label_selector="kubernetes.io/service-name=" + name, _request_timeout=_TIMEOUT).items
            if not any(e.conditions and e.conditions.ready for s in slices for e in s.endpoints or []):
                return False
            step = "virtualservice"
            vs = self._custom.get_namespaced_custom_object(**_VIRTUAL_SERVICE_GVR.kwargs(ns, f"notebook-{ns}-{name}"),
                                                           _request_timeout=_TIMEOUT)
            path = f"/notebook/{ns}/{name}/"
            return bool(vs.get("spec", {}).get("gateways")) and any(
                m.get("uri", {}).get("prefix") == path for h in vs.get("spec", {}).get("http", []) for m in h.get("match", []))
        except ApiException as e:
            logger.warning("notebook route check failed: %s/%s step=%s status=%s", ns, name, step, e.status)
            return False
        except Exception as e:
            logger.warning("notebook route check failed: %s/%s step=%s error=%s", ns, name, step, type(e).__name__)
            return False


    # ───────── PVC / Pod ─────────

    @_wrap_notebook_error
    def read_pvc(self, ns: str, name: str) -> NotebookPvc | None:
        """PVC 조회. 없으면 None"""
        raw = _or_none(self._core.read_namespaced_persistent_volume_claim, name, ns, _request_timeout=_TIMEOUT)
        return None if raw is None else NotebookPvc(raw)


    @_wrap_notebook_error
    def list_wlm_pvcs(self, ns: str) -> list:
        """WLM이 만든(NOTEBOOK_LABEL이 붙은) PVC 목록"""
        return self._core.list_namespaced_persistent_volume_claim(ns, label_selector=NOTEBOOK_LABEL,
            _request_timeout=_TIMEOUT).items


    @_wrap_notebook_error
    def mounted_pvc_names(self, ns: str) -> set[str]:
        """namespace의 Pod가 지금 마운트하고 있는 PVC 이름들 (WLM 외 Pod 포함)"""
        names = set()
        for pod in self._core.list_namespaced_pod(ns, _request_timeout=_TIMEOUT).items:
            for v in pod.spec.volumes or []:
                if v.persistent_volume_claim:
                    names.add(v.persistent_volume_claim.claim_name)
        return names


    @_wrap_notebook_error
    def create_pvc(self, ns: str, body: dict) -> None:
        """PVC 생성. 이미 있으면 무시"""
        _ignore_conflict(self._core.create_namespaced_persistent_volume_claim, ns, body)


    @_wrap_notebook_error
    def delete_pvc(self, ns: str, name: str) -> None:
        """PVC 삭제 요청. 이미 없으면 무시. 보호 finalizer 때문에 바로 사라지지 않을 수 있다(조회로 확인)"""
        _or_none(self._core.delete_namespaced_persistent_volume_claim, name, ns)


    # ───────── Secret ─────────

    @_wrap_notebook_error
    def read_secret(self, ns: str, name: str) -> GitCredentialSecret | None:
        """Git 인증 Secret 조회. 없으면 None"""
        raw = _or_none(self._core.read_namespaced_secret, name, ns)
        return None if raw is None else GitCredentialSecret(raw)


    @_wrap_notebook_error
    def create_secret(self, ns: str, body: dict) -> None:
        """Secret 생성. 이미 있으면 409 그대로 오류 (토큰 값이 다른 Secret을 덮지 않기 위해 호출 쪽에서 판단)"""
        self._core.create_namespaced_secret(ns, body)


    @_wrap_notebook_error
    def delete_secret(self, ns: str, name: str) -> None:
        """Secret 삭제. 이미 없으면 무시"""
        _or_none(self._core.delete_namespaced_secret, name, ns)


    # ───────── ConfigMap ─────────

    @_wrap_notebook_error
    def read_config_map(self, ns: str, name: str):
        """ConfigMap 조회 (이미지 카탈로그용). 없으면 오류"""
        return self._core.read_namespaced_config_map(name, ns)


    @_wrap_notebook_error
    def list_config_maps(self, ns: str, label_selector: str) -> list:
        return self._core.list_namespaced_config_map(ns, label_selector=label_selector).items
