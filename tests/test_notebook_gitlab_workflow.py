import test_notebook
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import SecretStr
import requests

from app.core.config import config
from app.gitlab.client import GitLabClient
from app.gitlab.client_exception import GitLabError
from app.notebook.k8s.exception import NotebookApiException
from app.notebook.gitlab.secret import GitCredentialSecret
from app.notebook.gitlab.provisioner import provision, cleanup
from app.notebook.notebook.schema import Create
from app.notebook import image_service, notebook_service, reconcile_service
from app.notebook.notebook.mapper import to_notebook_detail
from app.notebook.reconcile.reconciler import reconcile
from app.notebook.exception import NotebookOperationError
from app.notebook.notebook.model import Notebook
from datetime import datetime, timezone
from app.endpoint.notebook import notebook_router


class GitLabWorkflowTests(unittest.TestCase):
    def setUp(self):
        settings = {"NOTEBOOK_NAMESPACE": "test", "NOTEBOOK_WORKSPACE_ENABLED": False,
                    "NOTEBOOK_GIT_IMAGE": "approved-git",
                    "GITLAB_URL": "https://git.example.com", "GITLAB_NAMESPACE_PATH": "default",
                    "GITLAB_NAMESPACE_ID": 0,
                    "GITLAB_NOTEBOOK_TOKEN_ACCESS_LEVEL": 30, "GITLAB_NOTEBOOK_TOKEN_TTL_DAYS": 7}
        for key, value in settings.items():
            p = patch.object(config, key, value)
            p.start()
            self.addCleanup(p.stop)

    def request(self, git=None):
        return Create(**test_notebook.body(git or {"source": "NEW", "projectName": "training"}))

    def prepared(self, git=None, project=None):
        # project: GitLab에 이미 있는 저장소(find_project 결과). None이면 없음
        gl = Mock()
        gl.find_project.return_value = project
        with patch("app.notebook.gitlab.service.GitLabClient", return_value=gl):
            return notebook_service.prepare(self.request(git), [{"value": "allowed-image", "ide": "jupyter"}])[1].raw

    def existing(self, **overrides):
        project = {"id": 42, "name": "Existing", "path": "Existing-Repo", "path_with_namespace": "default/Existing-Repo",
                   "default_branch": "develop", "archived": False}
        project.update(overrides)
        return project

    def api(self, results):
        api = object.__new__(GitLabClient)
        api.base = "https://git.example.com"
        api.request = Mock(side_effect=results)
        return api

    def row(self):
        row = test_notebook.row("RUNNING")
        row.spec["git"].update(projectName="training", groupPath="default", createGroupIfMissing=True,
                               projectPath="default/training", credentialSecret="nb-git", createIfMissing=True,
                               tokenAccessLevel=30, tokenTtlDays=7)
        return row

    def provision_api(self):
        api = Mock()
        api.ensure_group.return_value = {"id": 2}
        api.ensure_project.return_value = {"id": 7}
        api.project_token.return_value = {"id": 9, "token": "fake-notebook-token", "expires_at": "2099-01-01"}
        return api

    def secret(self, row, token_id="9", expiry="2099-01-01"):
        return GitCredentialSecret(SimpleNamespace(metadata=SimpleNamespace(
            labels={"wlm-notebook": row.id, "gitlab-project": "7"},
            annotations={"gitlab-token-id": token_id, "gitlab-token-expires-at": expiry}),
            data={"token": "encoded-fake-token", "askpass": "encoded-script"}))

    def test_new_repository_prepares_default_group_and_notebook_secret(self):
        spec = self.prepared()
        self.assertEqual(spec["git"]["source"], "NEW")
        self.assertTrue(spec["git"]["createIfMissing"])
        self.assertTrue(spec["git"]["createGroupIfMissing"])
        self.assertEqual(spec["git"]["groupPath"], "default")
        self.assertTrue(spec["git"]["pushEnabled"])
        self.assertNotIn("token", spec["git"])
        self.assertNotIn("projectId", spec["git"])
        self.assertNotIn("ref", spec["git"])  # provision에서 기본 브랜치로 채움
        self.assertEqual(spec["git"]["directory"], "project")   # 요청으로 받지 않고 고정
        self.assertEqual(spec["gitAuthor"]["source"], "CONFIG")

    def test_project_name_only_path_and_notebook_specific_credentials(self):
        a, b = self.prepared(), self.prepared()
        self.assertEqual(a["git"]["projectPath"], b["git"]["projectPath"])
        self.assertNotEqual(a["git"]["credentialSecret"], b["git"]["credentialSecret"])
        self.assertEqual(a["git"]["projectPath"], "default/training")
        self.assertEqual(a["git"]["repositoryUrl"], "https://git.example.com/default/training.git")

    def test_new_repository_name_taken_is_conflict(self):
        with self.assertRaises(HTTPException) as caught:
            self.prepared(project=self.existing(path_with_namespace="default/training"))
        self.assertEqual((caught.exception.status_code, caught.exception.detail), (409, "GIT_REPOSITORY_ALREADY_EXISTS"))

    def test_git_is_required(self):
        from pydantic import ValidationError
        body = test_notebook.body()
        body.pop("git")
        with self.assertRaises(ValidationError):
            Create(**body)

    def test_git_source_validation(self):
        from pydantic import ValidationError
        invalid = ({"projectName": "x"}, {"source": "NEW"}, {"source": "COPY", "projectName": "x"},
                   {"source": "NEW", "projectName": "Has-Upper"}, {"source": "NEW", "projectName": "a" * 42},
                   {"source": "EXISTING", "projectName": "team/repo"}, {"source": "EXISTING", "projectName": "repo.git"},
                   {"source": "EXISTING", "projectName": "../repo"},
                   {"source": "NEW", "projectName": "x", "createIfMissing": True},
                   {"source": "EXISTING", "projectName": "x", "projectId": 42},
                   {"source": "EXISTING", "repositoryUrl": "https://git.example.com/a/b.git"})
        for git in invalid:
            with self.assertRaises(ValidationError, msg=str(git)):
                Create(**test_notebook.body(git))
        # 기존 저장소 이름은 GitLab 경로 규칙(대문자·점·밑줄 포함) 허용
        Create(**test_notebook.body({"source": "EXISTING", "projectName": "My_Repo.v2"}))

    def test_existing_repository_uses_gitlab_path_and_default_branch(self):
        git = self.prepared({"source": "EXISTING", "projectName": "existing-repo"}, project=self.existing())["git"]
        self.assertEqual(git["source"], "EXISTING")
        self.assertEqual(git["projectPath"], "default/Existing-Repo")
        self.assertEqual(git["projectName"], "Existing-Repo")
        self.assertEqual(git["ref"], "develop")
        self.assertEqual(git["projectId"], 42)
        self.assertFalse(git["createIfMissing"])
        self.assertFalse(git["createGroupIfMissing"])
        self.assertEqual(git["repositoryUrl"], "https://git.example.com/default/Existing-Repo.git")

    def test_git_accepts_only_source_and_project_name(self):
        from pydantic import ValidationError
        for extra in ({"ref": "feature-x"}, {"directory": "src"}):
            with self.assertRaises(ValidationError, msg=str(extra)):
                Create(**test_notebook.body({"source": "EXISTING", "projectName": "existing-repo", **extra}))
        git = self.prepared({"source": "EXISTING", "projectName": "existing-repo"}, project=self.existing())["git"]
        self.assertEqual((git["directory"], git["ref"]), ("project", "develop"))

    def test_existing_repository_checks(self):
        cases = [(None, 404, "GIT_REPOSITORY_NOT_FOUND"),
                 (self.existing(archived=True), 400, "GIT_REPOSITORY_NOT_ALLOWED"),
                 (self.existing(default_branch=None), 409, "GIT_REPOSITORY_EMPTY")]
        for project, status, code in cases:
            with self.assertRaises(HTTPException) as caught:
                self.prepared({"source": "EXISTING", "projectName": "existing-repo"}, project=project)
            self.assertEqual((caught.exception.status_code, caught.exception.detail), (status, code))

    def test_repository_lookup_uses_managed_group_and_gitlab_errors_are_503(self):
        gl = Mock()
        with patch("app.notebook.gitlab.service.GitLabClient", return_value=gl):
            gl.find_project.return_value = None
            notebook_service.prepare(self.request(), [{"value": "allowed-image", "ide": "jupyter"}])
            gl.find_project.assert_called_once_with("default/training")
            gl.find_project.side_effect = GitLabError("GITLAB_CONNECTION_FAILED")
            with self.assertRaises(HTTPException) as caught:
                notebook_service.prepare(self.request(), [{"value": "allowed-image", "ide": "jupyter"}])
        self.assertEqual((caught.exception.status_code, caught.exception.detail), (503, "GITLAB_UNAVAILABLE"))

    def test_provision_fills_default_branch_when_ref_omitted(self):
        row, client, api = self.row(), Mock(), self.provision_api()
        row.spec["git"].pop("ref")
        api.ensure_project.return_value = {"id": 7, "default_branch": "develop"}
        client.read_secret.return_value = self.secret(row)
        provision(row, client, api)
        self.assertEqual(row.spec["git"]["ref"], "develop")

    def test_new_repository_allows_developer_push_before_token(self):
        row, client, api = self.row(), Mock(), self.provision_api()   # row: createIfMissing=True (NEW)
        row.spec["git"].pop("ref")
        api.ensure_project.return_value = {"id": 7, "default_branch": "main"}
        client.read_secret.return_value = None
        events = []
        api.allow_developer_push.side_effect = lambda *a: events.append(("protect",) + a)
        api.project_token.side_effect = lambda *a, **kw: events.append(("token",)) or {"id": 9, "token": "t", "expires_at": "2099-01-01"}
        provision(row, client, api)
        self.assertEqual(events, [("protect", 7, "main"), ("token",)])

    def test_existing_repository_protection_is_untouched(self):
        row, client, api = self.row(), Mock(), self.provision_api()
        row.spec["git"].update(createIfMissing=False, createGroupIfMissing=False)
        client.read_secret.return_value = self.secret(row)
        provision(row, client, api)
        api.allow_developer_push.assert_not_called()

    def test_protect_failure_stops_before_token_creation(self):
        row, client, api = self.row(), Mock(), self.provision_api()
        api.allow_developer_push.side_effect = GitLabError("GITLAB_BRANCH_PROTECT_FAILED")
        with self.assertRaises(GitLabError) as caught:
            provision(row, client, api)
        self.assertEqual(caught.exception.code, "GITLAB_BRANCH_PROTECT_FAILED")
        api.project_token.assert_not_called()

    def test_provision_stops_when_selected_project_was_replaced(self):
        row, client, api = self.row(), Mock(), self.provision_api()
        row.spec["git"]["projectId"] = 99   # 선택 당시 ID와 현재 경로의 프로젝트 ID가 다름
        with self.assertRaises(NotebookOperationError) as caught:
            provision(row, client, api)
        self.assertEqual(caught.exception.code, "GITLAB_PROJECT_PATH_MISMATCH")
        api.project_token.assert_not_called()

    def test_non_default_group_is_not_auto_created(self):
        with patch.object(config, "GITLAB_NAMESPACE_PATH", "team/a"):
            git = self.prepared()["git"]
        self.assertEqual(git["groupPath"], "team/a")
        self.assertFalse(git["createGroupIfMissing"])

    def test_unset_policy_fails_before_provisioning_writes(self):
        row, api = self.row(), self.provision_api()
        row.spec["git"]["tokenAccessLevel"] = 0
        with self.assertRaises(NotebookOperationError) as caught:
            provision(row, Mock(), api)
        self.assertEqual(caught.exception.code, "GITLAB_TOKEN_POLICY_NOT_CONFIGURED")
        api.ensure_group.assert_not_called()
        api.project_token.assert_not_called()
        with patch.object(config, "GITLAB_NOTEBOOK_TOKEN_TTL_DAYS", 0):
            with self.assertRaises(HTTPException) as caught:
                self.prepared()
        self.assertEqual(caught.exception.detail, "GITLAB_TOKEN_POLICY_NOT_CONFIGURED")

    def test_default_group_is_created_private_when_missing(self):
        api = self.api([None, {"id": 2, "full_path": "default"}])
        self.assertEqual(api.ensure_group("default", True)["id"], 2)
        self.assertEqual(api.request.call_args.args, ("POST", "/groups", {"name": "default", "path": "default", "visibility": "private"}))

    def test_existing_group_is_reused(self):
        api = self.api([{"id": 2, "full_path": "default"}])
        api.ensure_group("default", True)
        self.assertEqual(api.request.call_count, 1)

    def test_group_conflict_or_lost_post_response_is_recovered(self):
        api = self.api([None, GitLabError("GITLAB_REQUEST_FAILED"), {"id": 2, "full_path": "default"}])
        self.assertEqual(api.ensure_group("default", True)["id"], 2)
        self.assertEqual(api.request.call_count, 3)

    def test_missing_group_is_created_with_its_own_path(self):
        # 만들어도 되는 그룹인지는 Notebook(createGroupIfMissing)이 정하고, client는 받은 경로 그대로 만든다
        api = self.api([None, {"id": 3, "full_path": "team"}])
        self.assertEqual(api.ensure_group("team", True)["id"], 3)
        self.assertEqual(api.request.call_args.args, ("POST", "/groups", {"name": "team", "path": "team", "visibility": "private"}))

    def test_project_creation_needs_namespace_id(self):
        api = self.api([None])
        with self.assertRaises(GitLabError) as caught:
            api.ensure_project("default/repo", True)
        self.assertEqual(caught.exception.code, "GITLAB_NAMESPACE_NOT_CONFIGURED")

    def test_other_missing_groups_are_not_created(self):
        api = self.api([None])
        with self.assertRaises(GitLabError):
            api.ensure_group("tenants/a", True)
        self.assertEqual(api.request.call_count, 1)

    def test_mismatched_group_path_is_rejected(self):
        api = self.api([{"id": 2, "full_path": "other"}])
        with self.assertRaises(GitLabError):
            api.ensure_group("default", True)

    def test_group_lookup_authorization_failure_does_not_create_or_fall_back(self):
        api = self.api([GitLabError("GITLAB_REQUEST_FAILED")])
        with self.assertRaises(GitLabError):
            api.ensure_group("tenants/a", False)
        self.assertEqual(api.request.call_count, 1)

    def test_project_conflict_is_recovered_and_namespace_id_is_resolved(self):
        project = {"id": 7, "path_with_namespace": "default/repo", "http_url_to_repo": "https://git.example.com/default/repo.git"}
        api = self.api([None, GitLabError("GITLAB_REQUEST_FAILED"), project])
        self.assertEqual(api.ensure_project("default/repo", True, namespace_id=2)["id"], 7)
        self.assertEqual(api.request.call_args_list[1].args[2]["namespace_id"], 2)

    # read_secret: None = 404(없음), NotebookApiException = 그 외 조회 실패
    def test_existing_secret_prevents_duplicate_token_creation(self):
        row, client, api = self.row(), Mock(), self.provision_api()
        client.read_secret.return_value = self.secret(row)
        provision(row, client, api)
        api.project_token.assert_not_called()
        api.revoke_named_tokens.assert_not_called()

    def test_expired_secret_fails_without_automatic_rotation(self):
        row, client, api = self.row(), Mock(), self.provision_api()
        client.read_secret.return_value = self.secret(row, expiry="2000-01-01")
        with self.assertRaises(NotebookOperationError) as caught:
            provision(row, client, api)
        self.assertEqual(caught.exception.code, "GIT_CREDENTIAL_EXPIRED")   # reasonCode로 그대로 남음
        api.project_token.assert_not_called()

    def test_secret_read_failure_stops_before_token_creation(self):
        row, client, api = self.row(), Mock(), self.provision_api()
        client.read_secret.side_effect = NotebookApiException()
        with self.assertRaises(NotebookApiException):
            provision(row, client, api)
        api.revoke_named_tokens.assert_not_called()
        api.project_token.assert_not_called()

    def test_secret_save_failure_revokes_new_token(self):
        row, client, api = self.row(), Mock(), self.provision_api()
        client.read_secret.return_value = None
        client.create_secret.side_effect = NotebookApiException()
        with self.assertRaises(NotebookApiException):
            provision(row, client, api)
        api.revoke.assert_called_once_with(7, 9)
        api.revoke_named_tokens.assert_called_once_with(7, row.id)

    def test_lost_secret_response_keeps_successfully_saved_token(self):
        row, client, api = self.row(), Mock(), self.provision_api()
        client.read_secret.side_effect = [None, self.secret(row)]
        client.create_secret.side_effect = NotebookApiException()
        provision(row, client, api)
        api.revoke.assert_not_called()
        self.assertEqual(row.spec["git"]["projectId"], 7)

    def test_saved_but_invalid_secret_revokes_new_token(self):
        row, client, api = self.row(), Mock(), self.provision_api()
        client.read_secret.side_effect = [None, self.secret(row, expiry="2000-01-01")]
        client.create_secret.side_effect = NotebookApiException()
        with self.assertRaises(NotebookOperationError):
            provision(row, client, api)
        api.revoke.assert_called_once_with(7, 9)

    def test_unknown_secret_persistence_outcome_is_recoverable_without_revocation(self):
        row, client, api = self.row(), Mock(), self.provision_api()
        client.read_secret.side_effect = [None, NotebookApiException()]
        client.create_secret.side_effect = NotebookApiException()
        with self.assertRaises(NotebookApiException):
            provision(row, client, api)
        api.revoke.assert_not_called()
        # On the next attempt, an absent Secret causes named-orphan revocation.
        client.read_secret.side_effect = None
        client.read_secret.return_value = None
        client.create_secret.side_effect = None
        provision(row, client, api)
        self.assertEqual(api.revoke_named_tokens.call_count, 2)

    def test_secret_conflict_reuses_valid_secret_and_revokes_unused_token(self):
        row, client, api = self.row(), Mock(), self.provision_api()
        client.read_secret.side_effect = [None, self.secret(row, token_id="8")]
        client.create_secret.side_effect = NotebookApiException()
        provision(row, client, api)
        api.revoke.assert_called_once_with(7, 9)

    def test_configured_namespace_id_mismatch_stops_before_project_creation(self):
        with patch.object(config, "GITLAB_NAMESPACE_ID", 3):
            api = self.provision_api()
            with self.assertRaises(NotebookOperationError) as caught:
                provision(self.row(), Mock(), api)
            api.ensure_project.assert_not_called()
        self.assertEqual(caught.exception.code, "GITLAB_NAMESPACE_MISMATCH")

    def test_reconciler_provisions_git_before_notebook_creation(self):
        row, client, api = self.row(), Mock(), self.provision_api()
        row.operation = "CREATING"
        client.get_notebook_cr.return_value = None
        client.read_secret.return_value = None
        events = []
        api.ensure_group.side_effect = lambda *a: events.append("group") or {"id": 2}
        api.ensure_project.side_effect = lambda *a, **kw: events.append("project") or {"id": 7}
        api.project_token.side_effect = lambda *a, **kw: events.append("token") or {"id": 9, "token": "fake", "expires_at": "2099-01-01"}
        client.create_secret.side_effect = lambda *a: events.append("secret")
        client.create_notebook_cr.side_effect = lambda *a: events.append("notebook")
        # Secret·PVC 규칙 자체는 test_notebook_resources에서 검증
        with patch("app.notebook.gitlab.provisioner.GitLabClient", return_value=api), \
                patch("app.notebook.reconcile.reconciler.validate_git_secret"), patch("app.notebook.reconcile.reconciler.ensure_volumes"):
            reconcile(row, client)
        self.assertEqual(events, ["group", "project", "token", "secret", "notebook"])
        self.assertEqual(client.create_notebook_cr.call_args.args[2].git.project_id, 7)
        self.assertNotIn("fake", str(row.spec))

    def test_revoke_failure_keeps_secret_for_retry(self):
        row, client, api = self.row(), Mock(), self.provision_api()
        client.read_secret.return_value = self.secret(row)
        api.revoke.side_effect = GitLabError("GITLAB_TOKEN_REVOKE_FAILED")
        with self.assertRaises(GitLabError):
            cleanup(row, client, api)
        client.delete_secret.assert_not_called()

    def test_delete_without_secret_recovers_named_orphan_token(self):
        row, client, api = self.row(), Mock(), self.provision_api()
        client.read_secret.return_value = None
        cleanup(row, client, api)
        api.ensure_project.assert_called_once_with("default/training", False)
        api.revoke_named_tokens.assert_called_once_with(7, row.id)

    def test_cleanup_revokes_by_name_when_secret_token_info_is_broken(self):
        row, client, api = self.row(), Mock(), self.provision_api()
        client.read_secret.return_value = self.secret(row, token_id="not-a-number")
        cleanup(row, client, api)
        api.revoke.assert_not_called()                                 # 토큰 ID를 알 수 없음
        api.revoke_named_tokens.assert_called_once_with(7, row.id)     # 프로젝트는 Secret 라벨에서
        client.delete_secret.assert_called_once_with(row.namespace, "nb-git")

    def test_cleanup_secret_of_other_notebook_is_untouched(self):
        row, client, api = self.row(), Mock(), self.provision_api()
        other = self.row()
        other.id = "nb-other"
        client.read_secret.return_value = self.secret(other)
        with self.assertRaises(NotebookOperationError) as caught:
            cleanup(row, client, api)
        self.assertEqual(caught.exception.code, "GIT_CREDENTIAL_ACCESS_DENIED")
        api.revoke_named_tokens.assert_not_called()
        client.delete_secret.assert_not_called()

    def test_cleanup_secret_read_failure_does_not_revoke(self):
        row, client, api = self.row(), Mock(), self.provision_api()
        client.read_secret.side_effect = NotebookApiException()
        with self.assertRaises(NotebookApiException):
            cleanup(row, client, api)
        api.revoke.assert_not_called()
        api.revoke_named_tokens.assert_not_called()
        client.delete_secret.assert_not_called()

    def test_lost_token_post_response_revokes_only_notebook_named_tokens(self):
        api = self.api([GitLabError("GITLAB_CONNECTION_FAILED"), [
            {"id": 9, "name": "nb-test", "revoked": False},
            {"id": 10, "name": "another-notebook", "revoked": False}]])
        api.revoke = Mock()
        with self.assertRaises(GitLabError):
            api.project_token(7, "nb-test", access_level=30, ttl_days=7)
        api.revoke.assert_called_once_with(7, 9)

    def test_orphan_lookup_paginates_before_revoking(self):
        api = self.api([[{"id": i, "name": "other", "revoked": False} for i in range(100)],
                        [{"id": 101, "name": "nb-test", "revoked": False}]])
        api.revoke = Mock()
        api.revoke_named_tokens(7, "nb-test")
        self.assertIn("page=2", api.request.call_args.args[1])
        api.revoke.assert_called_once_with(7, 101)

    def test_http_errors_never_expose_upstream_body_or_credentials(self):
        with patch.object(config, "GITLAB_API_TOKEN", SecretStr("fake-admin-token")):
            api = GitLabClient()
            with patch("requests.request", side_effect=requests.Timeout("fake-sensitive-response")):
                with self.assertRaises(GitLabError) as caught:
                    api.request("GET", "/groups/default")
            self.assertEqual(str(caught.exception), "GITLAB_CONNECTION_FAILED")
        self.assertEqual(str(GitLabError("fake-sensitive-response")), "GITLAB_REQUEST_FAILED")

    def model_row(self):
        """sync_once는 Notebook 모델 메서드(mark_failed 등)를 쓰므로 실제 모델 객체로 만든다"""
        return self.row()

    def test_reconciler_persists_only_allowlisted_error_and_logs_no_upstream_text(self):
        row, client, db = self.model_row(), Mock(), Mock()
        row.operation = "CREATING"
        row.operation_started_at = datetime.now(timezone.utc)
        db.scalar.return_value = True
        db.scalars.return_value.all.return_value = [row]
        client.get_notebook_cr.side_effect = GitLabError("fake-sensitive-response")
        with test_notebook.use_session(db):
            with self.assertLogs("app.notebook.reconcile.service", level="WARNING") as logs:
                reconcile_service.sync_once(client)
        self.assertEqual(row.error, "GITLAB_REQUEST_FAILED")
        self.assertEqual(row.operation, "FAILED")
        self.assertNotIn("fake-sensitive-response", str(logs.output))
        db.commit.assert_called_once()

    def test_reconciler_keeps_operation_error_code(self):
        for error, expected in [(NotebookOperationError("PVC_IN_USE"), "PVC_IN_USE"),
                                (RuntimeError("fake-upstream-body"), "CLUSTER_OPERATION_FAILED")]:
            row, client, db = self.model_row(), Mock(), Mock()
            row.desired_state, row.operation = "DELETED", "DELETING"
            row.operation_started_at = datetime.now(timezone.utc)
            db.scalar.return_value = True
            db.scalars.return_value.all.return_value = [row]
            client.get_notebook_cr.side_effect = error
            with test_notebook.use_session(db):
                with self.assertLogs("app.notebook.reconcile.service", level="WARNING") as logs:
                    reconcile_service.sync_once(client)
            self.assertEqual((row.operation, row.error), ("DELETE_FAILED", expected))
            self.assertNotIn("fake-upstream-body", str(logs.output))

    def test_token_request_uses_explicit_policy_and_repository_scopes(self):
        api = self.api([{"id": 9, "token": "fake", "expires_at": "2099-01-01"}])
        api.project_token(7, "nb-test", access_level=30, ttl_days=7)
        body = api.request.call_args.args[2]
        self.assertEqual(body["access_level"], 30)
        self.assertEqual(body["scopes"], ["write_repository"])
        self.assertNotIn("api", body["scopes"])

    def test_bodyless_delete_keeps_volumes_via_existing_action(self):
        app = FastAPI()
        app.include_router(notebook_router)
        row = self.row()
        row.workspace_id, row.created_at = "default", datetime.now(timezone.utc)
        row.conditions, row.error = [], None
        with patch.object(notebook_service, "action", return_value=to_notebook_detail(row)) as action:
            response = TestClient(app).delete("/api/notebooks/nb-test")
        self.assertEqual(response.status_code, 202)
        action.assert_called_once_with("nb-test", "DELETED", {})

    def test_endpoints_do_not_require_authorization_header(self):
        app = FastAPI()
        app.include_router(notebook_router)
        with patch.object(image_service, "images", return_value=[]):
            response = TestClient(app).get("/api/notebook-images")
        self.assertEqual(response.status_code, 200)


if __name__ == "__main__":
    unittest.main()
