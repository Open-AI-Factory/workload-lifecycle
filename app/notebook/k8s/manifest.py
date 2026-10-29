"""Kubeflow Notebook CR 본문(manifest) 생성.

client.create_notebook_cr가 실제 생성에, 미리보기 API(POST /api/notebooks/preview)가 응답에 쓴다.
Notebook CR을 받은 notebook-controller가 StatefulSet·Service·VirtualService를 만든다.
"""
import json

from app.notebook.enums import AccessMode, Ide, VolumeKind
from app.notebook.gitlab.secret import ASKPASS_KEY, GIT_AUTH_DIR
from app.notebook.k8s.labels import NOTEBOOK_LABEL

# Kubeflow 노트북 이미지가 여는 포트. notebook-controller가 이 포트로 Service를 만든다
NOTEBOOK_PORT = 8888
# Kubeflow 이미지 사용자(jovyan)의 UID·그룹. 볼륨 파일 그룹을 이 값으로 맞춰 쓰기 권한을 준다
_JOVYAN_USER_ID = 1000
_JOVYAN_GROUP_ID = 100
_GPU_RESOURCE = "nvidia.com/gpu"
# 공유 메모리(/dev/shm) 볼륨
SHARED_MEMORY_VOLUME = "shm"
SHARED_MEMORY_DIR = "/dev/shm"

# Git 인증 Secret(GitCredentialSecret)을 마운트하는 볼륨·경로. askpass 스크립트가 같은 디렉터리의 token 파일을 읽는다
GIT_AUTH_VOLUME = "git-auth"
_GIT_ASKPASS_PATH = f"{GIT_AUTH_DIR}/{ASKPASS_KEY}"
_GIT_AUTH_FILE_MODE = 0o550   # 소유자·그룹 읽기·실행 (askpass 스크립트 실행)
# clone init container에서 Workspace 볼륨을 마운트하는 경로 (_CLONE_SCRIPT 안의 /workspace와 같아야 함)
_CLONE_WORKSPACE_DIR = "/workspace"
# GitLab CA 인증서를 마운트할 때 쓰도록 예약해 둔 볼륨·경로 (지금은 붙이지 않음)
_GIT_CA_VOLUME = "git-ca"
_GIT_CA_DIR = "/git-ca"
# 사용자 볼륨이 쓰면 안 되는 이름과 경로(그 아래 포함). WLM이 Pod에 직접 붙이는 볼륨과 겹치지 않게 한다
RESERVED_VOLUME_NAMES = frozenset({SHARED_MEMORY_VOLUME, GIT_AUTH_VOLUME, _GIT_CA_VOLUME})
RESERVED_MOUNT_DIRS = frozenset({GIT_AUTH_DIR, _GIT_CA_DIR})
# 환경과 관계없이 Git HTTPS 인증서 검증을 끈다 (clone init container·Notebook 컨테이너 공통)
_GIT_SSL_VERIFY_OFF = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.sslVerify", "GIT_CONFIG_VALUE_0": "false"}
# 임시 디렉터리에 clone한 뒤 이름을 바꾼다. 재시작 때 이미 clone된 저장소(작업 내용)는 그대로 두고 작성자 설정만 다시 한다
_CLONE_SCRIPT = '''set -eu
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


def notebook_prefix(namespace: str, name: str) -> str:
    """Notebook 접속 경로. NB_PREFIX로 이미지에 전달되고, notebook-controller가 VirtualService를 이 경로로 만든다"""
    return f"/notebook/{namespace}/{name}"


def notebook_cr_manifest(name: str, namespace: str, spec: dict, git_image: str) -> dict:
    """Notebook CR 본문. 컨테이너·PVC 볼륨을 만들고, 공유 메모리·Git clone(init container)은 필요할 때 덧붙인다"""
    pod = _pod_spec(name, namespace, spec)
    if spec["resources"]["sharedMemory"]:
        _add_shared_memory(pod, spec["resources"])
    if spec.get("git"):
        _add_git_clone(pod, spec, git_image)
    return {"apiVersion": "kubeflow.org/v1", "kind": "Notebook",
            "metadata": {"name": name, "namespace": namespace, "labels": {NOTEBOOK_LABEL: name},
                         "annotations": _ide_annotations(spec["ide"], namespace, name)},
            "spec": {"template": {"metadata": {"labels": {NOTEBOOK_LABEL: name}}, "spec": pod}}}


def _pod_spec(name: str, namespace: str, spec: dict) -> dict:
    container = {"name": name, "image": spec["image"],
                 "ports": [{"containerPort": NOTEBOOK_PORT, "name": "notebook-port"}],
                 "env": [{"name": "NB_PREFIX", "value": notebook_prefix(namespace, name)}],
                 "resources": _container_resources(spec["resources"]),
                 "volumeMounts": [_pvc_mount(volume) for volume in spec["volumes"]]}
    return {"automountServiceAccountToken": False,
            "securityContext": {"fsGroup": _JOVYAN_GROUP_ID},
            "containers": [container],
            "volumes": [_pvc_volume(volume) for volume in spec["volumes"]]}


def _container_resources(resources: dict) -> dict:
    """requests는 요청 값, limits는 limit 값(생략하면 요청 값). GPU는 requests·limits에 같은 값"""
    requests = {"cpu": str(resources["cpu"]), "memory": f'{resources["memoryGi"]}Gi'}
    limits = {"cpu": str(resources.get("cpuLimit") or resources["cpu"]),
              "memory": f'{resources.get("memoryLimitGi") or resources["memoryGi"]}Gi'}
    if resources["gpu"]:
        requests[_GPU_RESOURCE] = limits[_GPU_RESOURCE] = str(resources["gpu"])
    return {"requests": requests, "limits": limits}


def _pvc_volume(volume: dict) -> dict:
    return {"name": volume["name"], "persistentVolumeClaim": {"claimName": volume["name"]}}


def _pvc_mount(volume: dict) -> dict:
    return {"name": volume["name"], "mountPath": volume["mountPath"],
            "readOnly": volume["accessMode"] == AccessMode.READ_ONLY_MANY}


def _add_shared_memory(pod: dict, resources: dict) -> None:
    """/dev/shm을 메모리 기반 볼륨으로 마운트한다 (PyTorch DataLoader 등). 크기는 요청 메모리만큼"""
    pod["volumes"].append({"name": SHARED_MEMORY_VOLUME, "emptyDir": {"medium": "Memory", "sizeLimit": f'{resources["memoryGi"]}Gi'}})
    pod["containers"][0]["volumeMounts"].append({"name": SHARED_MEMORY_VOLUME, "mountPath": SHARED_MEMORY_DIR})


def _ide_annotations(ide: str, namespace: str, name: str) -> dict:
    """VS Code·RStudio는 경로 prefix 아래에서 동작하지 못해 Istio가 요청 경로를 /로 바꿔 넘긴다.
    RStudio는 원래 경로를 헤더로 알려 줘야 화면 안 링크가 맞는다"""
    annotations = {}
    if ide in {Ide.VSCODE, Ide.RSTUDIO}:
        annotations["notebooks.kubeflow.org/http-rewrite-uri"] = "/"
    if ide == Ide.RSTUDIO:
        root_path = notebook_prefix(namespace, name) + "/"
        annotations["notebooks.kubeflow.org/http-headers-request-set"] = json.dumps({"X-RStudio-Root-Path": root_path})
    return annotations


def _add_git_clone(pod: dict, spec: dict, git_image: str) -> None:
    """Workspace 볼륨에 저장소를 clone하는 init container를 붙인다.
    Git Secret이 있으면 askpass로 인증하고, push가 허용되면 Notebook 컨테이너에서도 같은 인증을 쓴다"""
    git = spec["git"]
    container = pod["containers"][0]
    pod["initContainers"] = [_clone_container(spec, git_image)]
    if _has_git_secret(git):
        pod["volumes"].append(_git_auth_volume(git["credentialSecret"]))
    if _can_push(git):
        container["volumeMounts"].append(_git_auth_mount())
        container["env"].extend([_env("GIT_ASKPASS", _GIT_ASKPASS_PATH), _env("GIT_TERMINAL_PROMPT", "0")])
    container["env"].extend(_env(key, value) for key, value in _GIT_SSL_VERIFY_OFF.items())


def _clone_container(spec: dict, git_image: str) -> dict:
    git = spec["git"]
    mounts = [{"name": _workspace_volume_name(spec), "mountPath": _CLONE_WORKSPACE_DIR}]
    if _has_git_secret(git):
        mounts.append(_git_auth_mount())
    return {"name": "git-clone", "image": git_image,
            "command": ["/bin/sh", "-c", _clone_script(git)], "env": _clone_env(spec),
            "volumeMounts": mounts,
            "securityContext": {"runAsUser": _JOVYAN_USER_ID, "runAsGroup": _JOVYAN_GROUP_ID, "allowPrivilegeEscalation": False}}


def _clone_script(git: dict) -> str:
    """clone 본문 앞에 export 줄을 붙인다: 인증서 검증 끔, (Git Secret이 있으면) askpass"""
    exports = ["export " + " ".join(f"{key}={value}" for key, value in _GIT_SSL_VERIFY_OFF.items())]
    if _has_git_secret(git):
        exports.append(f"export GIT_ASKPASS={_GIT_ASKPASS_PATH}")
    return "\n".join(exports) + "\n" + _CLONE_SCRIPT


def _clone_env(spec: dict) -> list[dict]:
    """clone 스크립트 입력. 작성자가 있으면 clone한 저장소의 user.name·user.email로 설정된다"""
    git = spec["git"]
    env = [_env("GIT_URL", git["repositoryUrl"]), _env("GIT_REF", git["ref"]),
           _env("GIT_DIRECTORY", git["directory"]), _env("GIT_TERMINAL_PROMPT", "0")]
    author = spec.get("gitAuthor")
    if author:
        env.extend([_env("WLM_GIT_AUTHOR_NAME", author["name"]), _env("WLM_GIT_AUTHOR_EMAIL", author["email"])])
    return env


def _workspace_volume_name(spec: dict) -> str:
    return next(volume["name"] for volume in spec["volumes"] if volume["kind"] == VolumeKind.WORKSPACE)


def _git_auth_volume(secret_name: str) -> dict:
    return {"name": GIT_AUTH_VOLUME, "secret": {"secretName": secret_name, "defaultMode": _GIT_AUTH_FILE_MODE}}


def _git_auth_mount() -> dict:
    return {"name": GIT_AUTH_VOLUME, "mountPath": GIT_AUTH_DIR, "readOnly": True}


def _has_git_secret(git: dict) -> bool:
    return bool(git.get("credentialSecret"))


def _can_push(git: dict) -> bool:
    """Notebook 안에서 push할 수 있게 인증을 열어 줄지 (Git Secret이 있고 push 허용)"""
    if not _has_git_secret(git):
        return False
    return bool(git.get("pushEnabled"))


def _env(name: str, value: str) -> dict:
    return {"name": name, "value": value}
