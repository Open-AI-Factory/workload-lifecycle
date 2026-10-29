"""Notebook 매핑: 생성 요청 → 저장할 spec·Notebook 행, Notebook → 상세 응답(NotebookDetail)·접속 정보(access)."""
from urllib.parse import quote, urlencode, urlsplit

from app.core.config import config
from app.notebook.enums import Ide, NotebookDesiredState, NotebookOperation, NotebookState
from app.notebook.gitlab.spec import GitSpec
from app.notebook.notebook.model import Notebook
from app.notebook.notebook.schema import Create
from app.notebook.notebook.spec import NotebookSpec
from app.notebook.workspace import WorkspaceContext

# Kubeflow Jupyter 이미지는 홈(/home/jovyan)을 노트북 루트(--notebook-dir)로 띄운다
_JUPYTER_ROOT = "/home/jovyan"
# 상세 응답 git에 내보내는 필드 (토큰 정책·내부 처리용 필드는 제외)
_GIT_DETAIL_FIELDS = ("source", "projectName", "repositoryUrl", "ref", "directory", "projectId", "projectPath", "pushEnabled")


def to_notebook_spec(request: Create, workspace_id: str) -> NotebookSpec:
    """생성·미리보기 요청 → 저장할 spec (git은 따로 to_git_spec으로 만들어 with_git으로 채운다)"""
    return NotebookSpec({**request.model_dump(exclude_none=True, exclude={"git"}), "workspaceId": workspace_id})


def to_notebook_model(notebook_id: str, workspace: WorkspaceContext, spec: NotebookSpec) -> Notebook:
    """생성 요청으로 저장할 Notebook 행. 실제 리소스는 reconcile이 CREATING 작업으로 만든다"""
    return Notebook(id=notebook_id, namespace=workspace.namespace, workspace_id=workspace.workspace_id, spec=spec.raw,
                    state=NotebookState.PENDING, desired_state=NotebookDesiredState.RUNNING,
                    operation=NotebookOperation.CREATING, policies={}, conditions=[])


def to_notebook_detail(row: Notebook) -> dict:
    spec = row.notebook_spec
    git = spec.git
    return {"notebookId": row.id, "displayName": spec.display_name,
            "workspaceId": row.workspace_id, "k8sNamespace": row.namespace,
            "description": spec.description, "ide": spec.ide, "image": spec.image,
            "createdAt": row.created_at, "state": row.state,
            "desiredState": row.desired_state, "operationStatus": row.operation,
            "resources": spec.resources.raw, "volumes": [volume.raw for volume in spec.volumes],
            "conditions": row.conditions, "reasonCode": row.error,
            "gitUrl": git.repository_url if git else None, "gitRef": git.ref if git else None,
            "git": _git_detail(git),
            "installLog": [], "access": to_notebook_access(row), "gitAuthor": spec.git_author}


def _git_detail(git: GitSpec | None) -> dict:
    """상세 응답의 git (토큰 정책·내부 처리용 필드는 빼고 내보낸다)"""
    if git is None:
        return {}
    return {key: value for key, value in git.raw.items() if key in _GIT_DETAIL_FIELDS}


def to_notebook_access(row: Notebook) -> dict:
    """브라우저 접속 정보. 접속할 수 없으면 URL 없이 reasonCode로 이유를 알린다 (실제 인증은 Gateway에서)"""
    base = config.NOTEBOOK_PUBLIC_BASE_URL.rstrip("/")
    reason = _access_unavailable_reason(row, base)
    path = f"/notebook/{row.namespace}/{row.id}/" + _start_path(row.notebook_spec)
    ready = reason is None
    return {"ready": ready, "url": base + path if ready else None,
            "loginUrl": base + "/oauth2/start?" + urlencode({"rd": path}) if ready else None,
            "authenticationRequired": True, "reasonCode": reason}


def _access_unavailable_reason(row: Notebook, base: str) -> str | None:
    if not _is_public_base_url(base):
        return "NOTEBOOK_GATEWAY_NOT_CONFIGURED"
    if not row.is_ready:
        return "NOTEBOOK_NOT_READY"
    if not row.is_route_ready:
        return "NOTEBOOK_ROUTE_NOT_READY"
    return None


def _is_public_base_url(base: str) -> bool:
    """NOTEBOOK_PUBLIC_BASE_URL이 사용자 정보·쿼리·fragment 없는 http(s) 주소인지"""
    parsed = urlsplit(base)
    if parsed.scheme not in {"http", "https"}:
        return False
    if not parsed.netloc:
        return False
    return not (parsed.username or parsed.password or parsed.query or parsed.fragment)


def _start_path(spec: NotebookSpec) -> str:
    """접속 시 처음 열 위치 (Notebook 기본 경로 뒤에 붙는 상대 경로).
    jupyter는 git clone 디렉터리를 파일 탐색기로 연다(/lab/tree/<경로>). 그럴 수 없으면 기본 위치(홈)"""
    relative = _clone_dir_from_jupyter_root(spec)
    if relative is None:
        return ""
    return "lab/tree/" + quote(relative)


def _clone_dir_from_jupyter_root(spec: NotebookSpec) -> str | None:
    """Jupyter 루트 기준 clone 디렉터리 경로. jupyter가 아니거나 Git이 없거나 Workspace가 루트 밖이면 None"""
    if spec.ide != Ide.JUPYTER:
        return None
    if spec.git is None:
        return None
    if not spec.git.directory:
        return None
    mount = _workspace_mount_path(spec)
    if mount == _JUPYTER_ROOT:
        return spec.git.directory
    if mount.startswith(_JUPYTER_ROOT + "/"):
        return mount[len(_JUPYTER_ROOT) + 1:] + "/" + spec.git.directory
    return None


def _workspace_mount_path(spec: NotebookSpec) -> str:
    """Workspace 볼륨의 마운트 경로 (끝의 /는 뺀다). Workspace가 없으면 빈 문자열"""
    if spec.workspace_volume is None:
        return ""
    return spec.workspace_volume.mount_path.rstrip("/")
