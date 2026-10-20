"""Kubeflow v1 adapter; PVCs intentionally have no Notebook ownerReference."""
from datetime import datetime, timezone
from kubernetes import client, config as kube_config
from kubernetes.config.config_exception import ConfigException
from kubernetes.client.exceptions import ApiException
from app.core.config import config

STOP = "kubeflow-resource-stopped"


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
        workspace = next(v for v in spec["volumes"] if v["kind"] == "WORKSPACE")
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
    if spec["ide"] in {"vscode", "rstudio"}:
        annotations["notebooks.kubeflow.org/http-rewrite-uri"] = "/"
    if spec["ide"] == "rstudio":
        import json
        annotations["notebooks.kubeflow.org/http-headers-request-set"] = json.dumps({"X-RStudio-Root-Path": f"/notebook/{namespace}/{name}/"})
    return {"apiVersion": "kubeflow.org/v1", "kind": "Notebook",
            "metadata": {"name": name, "namespace": namespace, "labels": {"wlm-notebook": name}, "annotations": annotations},
            "spec": {"template": {"metadata": {"labels": {"wlm-notebook": name}}, "spec": pod}}}


class Cluster:
    def __init__(self):
        if config.NOTEBOOK_KUBECONFIG:
            kube_config.load_kube_config(config_file=config.NOTEBOOK_KUBECONFIG)
        else:
            try:
                kube_config.load_incluster_config()
            except ConfigException:
                kube_config.load_kube_config()
        self.custom = client.CustomObjectsApi()
        self.core = client.CoreV1Api()

    def get(self, ns, name):
        try:
            return self.custom.get_namespaced_custom_object("kubeflow.org", "v1", ns, "notebooks", name)
        except ApiException as e:
            if e.status == 404:
                return None
            raise

    def route_ready(self, ns, name):
        try:
            self.core.read_namespaced_service(name, ns, _request_timeout=10)
            slices = client.DiscoveryV1Api().list_namespaced_endpoint_slice(ns,
                label_selector="kubernetes.io/service-name=" + name, _request_timeout=10).items
            if not any(e.conditions and e.conditions.ready for s in slices for e in s.endpoints or []):
                return False
            vs = self.custom.get_namespaced_custom_object("networking.istio.io", "v1beta1", ns,
                "virtualservices", f"notebook-{ns}-{name}", _request_timeout=10)
            path = f"/notebook/{ns}/{name}/"
            return bool(vs.get("spec", {}).get("gateways")) and any(
                m.get("uri", {}).get("prefix") == path for h in vs.get("spec", {}).get("http", []) for m in h.get("match", []))
        except Exception:
            return False

    def pods(self, ns, name):
        return self.core.list_namespaced_pod(ns, label_selector=f"wlm-notebook={name}").items

    def stop(self, ns, name, stopped=True):
        self.custom.patch_namespaced_custom_object("kubeflow.org", "v1", ns, "notebooks", name,
            {"metadata": {"annotations": {STOP: datetime.now(timezone.utc).isoformat() if stopped else None}}})

    def delete(self, ns, name):
        try:
            self.custom.delete_namespaced_custom_object("kubeflow.org", "v1", ns, "notebooks", name,
                body=client.V1DeleteOptions(propagation_policy="Foreground"))
        except ApiException as e:
            if e.status != 404:
                raise

    def create(self, ns, name, spec, git_image):
        if self.get(ns, name):
            return
        secret_name = (spec.get("git") or {}).get("credentialSecret")
        if secret_name:
            secret = self.core.read_namespaced_secret(secret_name, ns)
            if (secret.metadata.labels or {}).get("wlm-notebook") != name:
                raise ValueError("GIT_CREDENTIAL_ACCESS_DENIED")
            if "askpass" not in (secret.data or {}):
                raise ValueError("GIT_CREDENTIAL_INVALID")
        for v in spec["volumes"]:
            try:
                pvc = self.core.read_namespaced_persistent_volume_claim(v["name"], ns)
                if pvc.metadata.deletion_timestamp:
                    raise ValueError("PVC_TERMINATING")
                if v["source"] == "NEW" and (pvc.metadata.labels or {}).get("wlm-notebook") != name:
                    raise ValueError("PVC_ALREADY_EXISTS")
                # EXISTING은 WLM이 만든(wlm-notebook 라벨) PVC만 재사용한다.
                if v["source"] == "EXISTING" and not (pvc.metadata.labels or {}).get("wlm-notebook"):
                    raise ValueError("PVC_ACCESS_DENIED")
            except ApiException as e:
                if e.status != 404 or v["source"] != "NEW":
                    raise
                body = {"apiVersion": "v1", "kind": "PersistentVolumeClaim",
                        "metadata": {"name": v["name"], "labels": {"wlm-notebook": name}},
                        "spec": {"accessModes": [v["accessMode"]], "resources": {"requests": {"storage": f'{v["sizeGi"]}Gi'}}}}
                if v.get("storageClass"):
                    body["spec"]["storageClassName"] = v["storageClass"]
                self.core.create_namespaced_persistent_volume_claim(ns, body)
        self.custom.create_namespaced_custom_object("kubeflow.org", "v1", ns, "notebooks", manifest(name, ns, spec, git_image))

    def delete_pvc(self, ns, name):
        try:
            pvc = self.core.read_namespaced_persistent_volume_claim(name, ns)
            # WLM이 만든(wlm-notebook 라벨) PVC만 삭제한다.
            if not (pvc.metadata.labels or {}).get("wlm-notebook"):
                raise ValueError("PVC_ACCESS_DENIED")
            # Do not delete a shared PVC mounted by any other pod.
            for pod in self.core.list_namespaced_pod(ns).items:
                if any(v.persistent_volume_claim and v.persistent_volume_claim.claim_name == name for v in pod.spec.volumes or []):
                    raise ValueError("PVC_IN_USE")
            self.core.delete_namespaced_persistent_volume_claim(name, ns)
            return False
        except ApiException as e:
            if e.status == 404:
                return True
            raise
