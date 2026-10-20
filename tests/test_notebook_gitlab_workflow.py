import test_notebook
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import SecretStr
import requests

from app.core.config import config
from app.gitlab.client import GitLabClient, GitLabError
from app.notebook.client_exception import NotebookApiException
from app.notebook.gitlab import provision, cleanup
from app.notebook.schema import Create
from app.notebook.service import prepare
from app.notebook.service import read
from app.notebook.service import reconcile
from app.notebook.service import sync_once
from datetime import datetime, timezone
from app.endpoint.notebook import notebook_router


class GitLabWorkflowTests(unittest.TestCase):
    def setUp(self):
        settings = {"NOTEBOOK_NAMESPACE": "test", "NOTEBOOK_WORKSPACE_ENABLED": False,
                    "NOTEBOOK_GITLAB_AUTO_LINK": True, "NOTEBOOK_GIT_IMAGE": "approved-git",
                    "GITLAB_URL": "https://git.example.com", "GITLAB_NAMESPACE_PATH": "default",
                    "GITLAB_NAMESPACE_ID": 0,
                    "GITLAB_NOTEBOOK_TOKEN_ACCESS_LEVEL": 30, "GITLAB_NOTEBOOK_TOKEN_TTL_DAYS": 7}
        for key, value in settings.items():
            p = patch.object(config, key, value)
            p.start()
            self.addCleanup(p.stop)

    def request(self, display="training"):
        body = test_notebook.spec()
        body.pop("git")
        body["displayName"] = display
        return Create(**body)

    def prepared(self, display="training"):
        return prepare(self.request(display), [{"value": "allowed-image", "ide": "jupyter"}])[1]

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
        return SimpleNamespace(metadata=SimpleNamespace(
            labels={"wlm-notebook": row.id, "gitlab-project": "7"},
            annotations={"gitlab-token-id": token_id, "gitlab-token-expires-at": expiry}),
            data={"token": "encoded-fake-token", "askpass": "encoded-script"})

    def test_gitless_request_prepares_default_group_and_notebook_secret(self):
        spec = self.prepared()
        self.assertTrue(spec["git"]["createGroupIfMissing"])
        self.assertEqual(spec["git"]["groupPath"], "default")
        self.assertTrue(spec["git"]["pushEnabled"])
        self.assertNotIn("token", spec["git"])
        self.assertNotIn("tenantId", spec["git"])
        self.assertEqual(spec["gitAuthor"]["source"], "CONFIG")

    def test_project_name_only_path_and_notebook_specific_credentials(self):
        a, b = self.prepared(), self.prepared()
        self.assertEqual(a["git"]["projectPath"], b["git"]["projectPath"])
        self.assertNotEqual(a["git"]["credentialSecret"], b["git"]["credentialSecret"])
        self.assertEqual(a["git"]["projectPath"], "default/training")
        self.assertEqual(a["git"]["repositoryUrl"], "https://git.example.com/default/training.git")

    def test_unicode_names_are_deterministic_and_distinct(self):
        a = self.prepared(display="학습 노트북")["git"]["projectPath"]
        self.assertEqual(a, self.prepared(display="학습 노트북")["git"]["projectPath"])
        self.assertNotEqual(a, self.prepared(display="학습노트북")["git"]["projectPath"])

    def test_auto_link_opt_out_preserves_gitless_requests(self):
        with patch.object(config, "NOTEBOOK_GITLAB_AUTO_LINK", False):
            self.assertNotIn("git", self.prepared())

    def test_non_default_group_is_not_auto_created(self):
        with patch.object(config, "GITLAB_NAMESPACE_PATH", "team/a"):
            git = self.prepared()["git"]
        self.assertEqual(git["groupPath"], "team/a")
        self.assertFalse(git["createGroupIfMissing"])

    def test_unset_policy_fails_before_provisioning_writes(self):
        row, api = self.row(), self.provision_api()
        row.spec["git"]["tokenAccessLevel"] = 0
        with self.assertRaises(GitLabError):
            provision(row, Mock(), api)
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
        with self.assertRaises(ValueError):
            provision(row, client, api)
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
        with self.assertRaises(ValueError):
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
            with self.assertRaises(GitLabError):
                provision(self.row(), Mock(), api)
            api.ensure_project.assert_not_called()

    def test_reconciler_provisions_git_before_notebook_creation(self):
        row, client, api = self.row(), Mock(), self.provision_api()
        row.operation = "CREATING"
        client.get_notebook.return_value = None
        client.read_secret.return_value = None
        events = []
        api.ensure_group.side_effect = lambda *a: events.append("group") or {"id": 2}
        api.ensure_project.side_effect = lambda *a, **kw: events.append("project") or {"id": 7}
        api.project_token.side_effect = lambda *a, **kw: events.append("token") or {"id": 9, "token": "fake", "expires_at": "2099-01-01"}
        client.create_secret.side_effect = lambda *a: events.append("secret")
        client.create_notebook.side_effect = lambda *a: events.append("notebook")
        with patch("app.notebook.gitlab.GitLabClient", return_value=api):
            reconcile(row, client)
        self.assertEqual(events, ["group", "project", "token", "secret", "notebook"])
        self.assertEqual(client.create_notebook.call_args.args[2]["git"]["projectId"], 7)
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

    def test_reconciler_persists_only_allowlisted_error_and_logs_no_upstream_text(self):
        row, client, db = self.row(), Mock(), Mock()
        row.operation = "CREATING"
        row.operation_started_at = datetime.now(timezone.utc)
        db.scalar.return_value = True
        db.scalars.return_value.all.return_value = [row]
        client.get_notebook.side_effect = GitLabError("fake-sensitive-response")
        with patch("app.notebook.service.session_factory") as factory:
            factory.return_value.__enter__.return_value = db
            with self.assertLogs("app.notebook.service", level="WARNING") as logs:
                sync_once(client)
        self.assertEqual(row.error, "GITLAB_REQUEST_FAILED")
        self.assertEqual(row.operation, "FAILED")
        self.assertNotIn("fake-sensitive-response", str(logs.output))
        db.commit.assert_called_once()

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
        with patch("app.endpoint.notebook.action", return_value=read(row)) as action:
            response = TestClient(app).delete("/api/notebooks/nb-test")
        self.assertEqual(response.status_code, 202)
        action.assert_called_once_with("nb-test", "DELETED", {})

    def test_endpoints_do_not_require_authorization_header(self):
        app = FastAPI()
        app.include_router(notebook_router)
        with patch("app.endpoint.notebook.images", return_value=[]):
            response = TestClient(app).get("/api/notebook-images")
        self.assertEqual(response.status_code, 200)


if __name__ == "__main__":
    unittest.main()
