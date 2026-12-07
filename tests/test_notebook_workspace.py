import test_notebook
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from fastapi import HTTPException
from app.core.config import config
from app.notebook.workspace import WorkspaceResolver
from app.notebook import image_service, notebook_service
from app.notebook.notebook.schema import Create
from app.notebook.k8s.cr import NotebookCR
from app.endpoint.notebook import listing


class WorkspaceTests(unittest.TestCase):
    def test_preview_skips_all_git_validation(self):
        from app.notebook.notebook.schema import Preview
        body = test_notebook.body()
        body["git"] = {"repositoryUrl": "invalid", "projectName": "invalid value"}
        with patch.object(config, "NOTEBOOK_GIT_IMAGE", ""):
            _, result, _ = notebook_service.prepare(Preview(**body), [{"value": "allowed-image", "ide": "jupyter"}], validate_git=False)
        self.assertNotIn("git", result.raw)

    def test_preview_does_not_require_git(self):
        from app.notebook.notebook.schema import Preview
        body = test_notebook.body()
        body.pop("git")
        _, result, _ = notebook_service.prepare(Preview(**body), [{"value": "allowed-image", "ide": "jupyter"}], validate_git=False)
        self.assertNotIn("git", result.raw)

    def setUp(self):
        self.patches = [patch.object(config, "NOTEBOOK_NAMESPACE", "legacy-ns"),
                        patch.object(config, "NOTEBOOK_WORKSPACE_ENABLED", True),
                        patch.object(config, "NOTEBOOK_DEFAULT_WORKSPACE_ID", "default"),
                        patch.object(config, "NOTEBOOK_WORKSPACE_NAMESPACES", {"research": "research-ns"})]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def test_default_is_backward_compatible(self):
        context = WorkspaceResolver().resolve(None)
        self.assertEqual((context.workspace_id, context.namespace), ("default", "legacy-ns"))

    def test_year_one_images_without_namespace(self):
        from app.endpoint.notebook import image_list
        with patch.object(config, "NOTEBOOK_WORKSPACE_ENABLED", False), patch.object(config, "NOTEBOOK_NAMESPACE", ""), patch.object(image_service, "images", return_value=[]):
            result = image_list()
            self.assertIn("items", result)
            self.assertNotIn("workspaceId", result)

    def test_year_one_rejects_nondefault_workspace(self):
        with patch.object(config, "NOTEBOOK_WORKSPACE_ENABLED", False):
            with self.assertRaises(HTTPException) as caught:
                WorkspaceResolver().resolve("research")
            self.assertEqual(caught.exception.detail, "WORKSPACE_FEATURE_DISABLED")

    def test_year_one_creation_requires_only_namespace(self):
        with patch.object(config, "NOTEBOOK_WORKSPACE_ENABLED", False), patch.object(config, "NOTEBOOK_NAMESPACE", ""):
            with self.assertRaises(HTTPException) as caught:
                WorkspaceResolver().resolve(None)
            self.assertEqual(caught.exception.detail, "NOTEBOOK_NAMESPACE_NOT_CONFIGURED")

    def test_workspace_mapping(self):
        self.assertEqual(WorkspaceResolver().resolve("research").namespace, "research-ns")

    def test_missing_mapping(self):
        with self.assertRaises(HTTPException) as caught:
            WorkspaceResolver().resolve("missing")
        self.assertEqual(caught.exception.status_code, 503)

    def test_prepare_uses_workspace_namespace(self):
        body = test_notebook.body()
        body["workspaceId"] = "research"
        gl = Mock()
        gl.find_project.return_value = None
        with patch.object(config, "NOTEBOOK_GIT_IMAGE", "git-image"), patch("app.notebook.gitlab.service.GitLabClient", return_value=gl), \
                patch.object(config, "GITLAB_NOTEBOOK_TOKEN_ACCESS_LEVEL", 30), patch.object(config, "GITLAB_NOTEBOOK_TOKEN_TTL_DAYS", 7):
            _, prepared, context = notebook_service.prepare(Create(**body), [{"value": "allowed-image", "ide": "jupyter"}])
        self.assertEqual(prepared.raw["workspaceId"], "research")
        self.assertEqual(context.namespace, "research-ns")
        self.assertNotIn("ownerLabel", prepared.raw)
        self.assertNotIn("tenantId", prepared.raw)

    def test_deleted_notebook_not_found(self):
        db = Mock()
        db.get.return_value = SimpleNamespace(workspace_id="research", state="DELETED")
        with test_notebook.use_session(db), self.assertRaises(HTTPException) as caught:
            notebook_service.get_notebook("nb")
        self.assertEqual(caught.exception.status_code, 404)

    def test_saved_namespace_survives_mapping_change(self):
        db = Mock()
        db.get.return_value = SimpleNamespace(workspace_id="research", state="RUNNING", namespace="old-ns")
        with test_notebook.use_session(db):
            self.assertEqual(notebook_service.get_notebook("nb").namespace, "old-ns")

    def test_listing_filters_workspace(self):
        db = Mock()
        with test_notebook.use_session(db):
            db.scalars.return_value.all.return_value = []
            self.assertEqual(listing("research"), [])
            statement = db.scalars.call_args.args[0]
            params = statement.compile().params
            self.assertIn("research", params.values())

    def test_reconciler_uses_saved_namespace(self):
        row = test_notebook.row("STOPPED")
        row.namespace = "old-ns"
        client = Mock()
        client.get_notebook_cr.return_value = NotebookCR({"metadata": {}})
        client.exists_notebook_pods.return_value = False
        from app.notebook.reconcile.reconciler import reconcile
        reconcile(row, client)
        client.set_stop_annotation.assert_called_once_with("old-ns", row.id)


if __name__ == "__main__":
    unittest.main()
