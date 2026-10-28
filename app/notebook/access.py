from urllib.parse import quote, urlsplit, urlencode
from app.core.config import config
from app.notebook.enums import Ide, NotebookDesiredState, NotebookOperation, NotebookState, VolumeKind

# Kubeflow Jupyter 이미지는 홈(/home/jovyan)을 노트북 루트(--notebook-dir)로 띄운다
JUPYTER_ROOT = "/home/jovyan"


def start_path(spec):
    """접속 시 처음 열 위치 (Notebook 기본 경로 뒤에 붙는 상대 경로).
    jupyter는 git clone 디렉터리(Workspace 볼륨/project)를 파일 탐색기로 연다(/lab/tree/<경로>).
    clone 디렉터리가 Jupyter 루트 밖이거나 Git이 없으면 기본 위치(홈)를 그대로 쓴다."""
    git = spec.get("git") or {}
    if spec.get("ide") != Ide.JUPYTER or not git.get("directory"):
        return ""
    workspace = next((v for v in spec.get("volumes") or [] if v.get("kind") == VolumeKind.WORKSPACE), {})
    mount = (workspace.get("mountPath") or "").rstrip("/")
    if mount == JUPYTER_ROOT:
        relative = git["directory"]
    elif mount.startswith(JUPYTER_ROOT + "/"):
        relative = mount[len(JUPYTER_ROOT) + 1:] + "/" + git["directory"]
    else:
        return ""
    return "lab/tree/" + quote(relative)


def access_info(row):
    base = config.NOTEBOOK_PUBLIC_BASE_URL.rstrip("/")
    parsed = urlsplit(base)
    configured = parsed.scheme in {"http", "https"} and bool(parsed.netloc) and not parsed.username and not parsed.password and not parsed.query and not parsed.fragment
    running = row.state == NotebookState.RUNNING and row.operation == NotebookOperation.NONE and row.desired_state == NotebookDesiredState.RUNNING
    routed = bool(row.spec.get("accessRoutingReady"))
    ready = bool(configured and running and routed)
    reason = ("NOTEBOOK_GATEWAY_NOT_CONFIGURED" if not configured
              else "NOTEBOOK_NOT_READY" if not running else "NOTEBOOK_ROUTE_NOT_READY" if not routed else None)
    path = f"/notebook/{row.namespace}/{row.id}/" + start_path(row.spec)
    return {"ready": ready, "url": base + path if ready else None,
            "loginUrl": base + "/oauth2/start?" + urlencode({"rd": path}) if ready else None,
            "authenticationRequired": True, "reasonCode": reason}
