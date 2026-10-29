"""Notebook API 처리 (HTTP 요청 스레드에서 실행).

요청을 검증하고 DB에 목표 상태(desired_state)·작업(operation)을 기록한 뒤 바로 응답한다.
실제 Kubernetes·GitLab 처리는 reconcile/worker.py의 백그라운드 스레드가 reconcile/reconciler.py로 진행한다.
"""
from uuid import uuid4

from fastapi import HTTPException

from app.core.config import config
from app.core.db import transactional
from app.notebook.enums import NotebookDesiredState
from app.notebook.exception import NotebookOperationError
from app.notebook.gitlab.author import git_author
from app.notebook.gitlab.mapper import to_git_spec
from app.notebook.gitlab.service import GitLabService
from app.notebook.gitlab.token import token_policy
from app.notebook.gitlab.validator import validate_project
from app.notebook.image.service import ImageService
from app.notebook.image.validator import validate_image_selection
from app.notebook.k8s.manifest import notebook_cr_manifest
from app.notebook.notebook.mapper import to_notebook_access, to_notebook_detail, to_notebook_model, to_notebook_spec
from app.notebook.notebook.model import Notebook
from app.notebook.notebook.repository import NotebookRepository
from app.notebook.gitlab.schema import Git
from app.notebook.notebook.schema import Create, Preview
from app.notebook.notebook.spec import NotebookSpec
from app.notebook.notebook.validator import (validate_access_ready, validate_action, validate_git_image, validate_launch,
                                    validate_notebook_found, validate_resource_limits)
from app.notebook.volume.service import VolumeService
from app.notebook.volume.validator import validate_volume_options
from app.notebook.workspace import WorkspaceContext, workspace_resolver


class NotebookService:
    def __init__(self, repo: NotebookRepository, gitlab_service: GitLabService, volume_service: VolumeService,
                 image_service: ImageService):
        self.repo = repo
        self.gitlab_service = gitlab_service
        self.volume_service = volume_service
        self.image_service = image_service


    def list_notebooks(self, workspace_id: str | None) -> list[dict]:
        """목록 API: 워크스페이스(생략하면 기본)의 삭제되지 않은 Notebook"""
        workspace_id = workspace_id or config.NOTEBOOK_DEFAULT_WORKSPACE_ID
        workspace_resolver.authorize(workspace_id)
        return [to_notebook_detail(row) for row in self.repo.get_all_not_deleted_by_workspace_id(workspace_id)]


    def get_notebook_detail(self, notebook_id: str) -> dict:
        """상세 API"""
        return to_notebook_detail(self.get_notebook(notebook_id))


    def preview(self, request: Preview) -> dict:
        """미리보기 API: Git을 뺀 요청·볼륨 검증 후 만들어질 Notebook CR 본문을 돌려준다 (아무것도 저장·생성하지 않음)"""
        notebook_id, spec, workspace = self.prepare(request, validate_git=False)
        spec["volumes"] = self.volume_service.prepare_volumes(workspace.namespace, NotebookSpec(spec).volumes)
        manifest = notebook_cr_manifest(notebook_id, workspace.namespace, NotebookSpec(spec), config.NOTEBOOK_GIT_IMAGE)
        return {"notebookId": notebook_id, "workspaceId": workspace.workspace_id, "manifest": manifest}


    def launch(self, notebook_id: str, ide: str) -> dict:
        """접속 URL API: 실행 중인 Notebook의 접속 정보 (Notebook을 시작하지는 않는다)"""
        row = self.get_notebook(notebook_id)
        validate_launch(row, ide)
        access = to_notebook_access(row)
        validate_access_ready(access)
        return {"ide": ide, **access}


    def get_notebook(self, notebook_id: str) -> Notebook:
        """삭제되지 않은 Notebook. 없으면 404"""
        row = self.repo.get_by_id(notebook_id)
        validate_notebook_found(row)
        return row


    def prepare(self, request: Create, catalog: list[dict] | None = None, *,
                validate_git: bool = True) -> tuple[str, dict, WorkspaceContext]:
        """생성·미리보기 요청을 검증하고 (Notebook ID, 저장할 spec, workspace)를 만든다. DB·클러스터는 바꾸지 않는다.
        미리보기(validate_git=False)는 Git 검증·설정을 건너뛴다"""
        workspace = workspace_resolver.resolve(request.workspaceId)
        self._validate_request(request, catalog)
        notebook_id = "nb-" + uuid4().hex[:20]          # Kubernetes 리소스 이름으로도 쓴다
        spec = to_notebook_spec(request, workspace.workspace_id)
        if validate_git:
            spec["git"] = self._prepare_git(request.git, notebook_id)
            spec["gitAuthor"] = git_author()
        return notebook_id, spec, workspace


    def _validate_request(self, request: Create, catalog: list[dict] | None) -> None:
        """이미지 선택(카탈로그) → 자원 상한 → 볼륨 설정값 순"""
        validate_image_selection(request.image, request.ide, self.image_service.images() if catalog is None else catalog)
        validate_resource_limits(request.resources)
        validate_volume_options(request.volumes)


    def _prepare_git(self, git_request: Git, notebook_id: str) -> dict:
        """Git 요청 → 저장할 spec.git. 저장소 규칙(NEW 이름 중복, EXISTING 존재·보관·빈 저장소)은 요청 시점에 바로 응답한다"""
        validate_git_image(config.NOTEBOOK_GIT_IMAGE)
        group_path = self.gitlab_service.managed_group_path()
        policy = self._token_policy()
        project = self.gitlab_service.find_project(f"{group_path}/{git_request.projectName}")
        validate_project(git_request.source, project)
        return to_git_spec(git_request, project, group_path, notebook_id, policy)


    def _token_policy(self) -> tuple[int, int]:
        """Notebook 토큰 권한·유효기간 설정. 없으면 아무것도 만들기 전에 503"""
        try:
            return token_policy()
        except NotebookOperationError:
            raise HTTPException(503, "GITLAB_TOKEN_POLICY_NOT_CONFIGURED") from None


    @transactional
    def create(self, request: Create) -> dict:
        """생성 요청: 검증한 뒤 PENDING·CREATING 상태로 저장하고 바로 응답한다 (실제 생성은 reconcile).
        잠금 → 저장소 예약 → 볼륨 검증 → 저장을 한 트랜잭션에서 해서, 같은 저장소·볼륨을 동시에 가져가지 못하게 한다"""
        notebook_id, spec, workspace = self.prepare(request)
        notebook_spec = NotebookSpec(spec)
        self.repo.lock_volumes_by_namespace(workspace.namespace)
        self.gitlab_service.reserve_project(notebook_spec.git.project_path, notebook_spec.git.project_id)
        spec["volumes"] = self.volume_service.prepare_volumes(workspace.namespace, notebook_spec.volumes)
        row = self.repo.create(to_notebook_model(notebook_id, workspace, spec))
        return to_notebook_detail(row)


    @transactional
    def action(self, notebook_id: str, desired: str, policies: dict | None = None, force: bool = False) -> dict:
        """시작·중지·삭제 요청: 지금 상태에서 받을 수 있는지 확인하고 목표 상태·작업을 기록한 뒤 바로 응답한다 (실제 처리는 reconcile)"""
        self.repo.lock_by_id(notebook_id)
        row = self.get_notebook(notebook_id)
        validate_action(row, desired, policies, force)
        if desired == NotebookDesiredState.DELETED:
            row.request_delete(policies, force)
        else:
            row.request_state(desired)
        return to_notebook_detail(row)
