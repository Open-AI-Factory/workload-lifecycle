import test_notebook
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from fastapi import HTTPException
from app.core.config import config
from app.notebook.auth import Principal
from app.notebook.workspace import WorkspaceResolver
from app.notebook.service import prepare, owned
from app.notebook.schema import Create
from app.endpoint.notebook import listing


class WorkspaceTests(unittest.TestCase):
    def test_preview_skips_all_git_validation(self):
        from app.notebook.schema import Preview
        spec = test_notebook.spec()
        spec["git"] = {"repositoryUrl": "invalid", "projectName": "invalid value"}
        user = Principal("alice", {"notebook:create"})
        with patch.object(config, "NOTEBOOK_GIT_IMAGE", ""), patch.object(config, "NOTEBOOK_GITLAB_AUTO_LINK", True):
            _, result, _ = prepare(Preview(**spec), user, [{"value": "allowed-image", "ide": "jupyter"}], validate_git=False)
        self.assertNotIn("git", result)

    def setUp(self):
        self.patches = [patch.object(config, "NOTEBOOK_NAMESPACE", "legacy-ns"),
                        patch.object(config, "NOTEBOOK_WORKSPACE_ENABLED", True),
                        patch.object(config, "NOTEBOOK_DEFAULT_WORKSPACE_ID", "default"),
                        patch.object(config, "NOTEBOOK_WORKSPACE_NAMESPACES", {"research": "research-ns"})]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)
        self.user = Principal("alice", {"notebook:create", "resource:read"}, frozenset({"research"}))

    def test_default_is_backward_compatible(self):
        context = WorkspaceResolver().resolve(None, Principal("alice", set()))
        self.assertEqual((context.workspace_id, context.namespace), ("default", "legacy-ns"))

    def test_year_one_images_without_namespace(self):
        from app.endpoint.notebook import image_list
        with patch.object(config, "NOTEBOOK_WORKSPACE_ENABLED", False), patch.object(config, "NOTEBOOK_NAMESPACE", ""), patch("app.endpoint.notebook.images", return_value=[]):
            result = image_list(self.user)
            self.assertIn("items", result)
            self.assertNotIn("workspaceId", result)

    def test_year_one_rejects_nondefault_workspace(self):
        with patch.object(config, "NOTEBOOK_WORKSPACE_ENABLED", False):
            with self.assertRaises(HTTPException) as caught:
                WorkspaceResolver().resolve("research", self.user)
            self.assertEqual(caught.exception.detail, "WORKSPACE_FEATURE_DISABLED")

    def test_year_one_creation_requires_only_namespace(self):
        with patch.object(config, "NOTEBOOK_WORKSPACE_ENABLED", False), patch.object(config, "NOTEBOOK_NAMESPACE", ""):
            with self.assertRaises(HTTPException) as caught:
                WorkspaceResolver().resolve(None, self.user)
            self.assertEqual(caught.exception.detail, "NOTEBOOK_NAMESPACE_NOT_CONFIGURED")

    def test_membership_and_mapping(self):
        self.assertEqual(WorkspaceResolver().resolve("research", self.user).namespace, "research-ns")

    def test_manage_does_not_bypass_membership(self):
        with self.assertRaises(HTTPException) as caught:
            WorkspaceResolver().resolve("research", Principal("alice", {"notebook:manage"}))
        self.assertEqual(caught.exception.status_code, 403)

    def test_missing_mapping(self):
        user = Principal("alice", set(), frozenset({"missing"}))
        with self.assertRaises(HTTPException) as caught:
            WorkspaceResolver().resolve("missing", user)
        self.assertEqual(caught.exception.status_code, 503)

    def test_prepare_uses_workspace_namespace(self):
        spec = test_notebook.spec()
        spec.pop("git")
        spec["workspaceId"] = "research"
        _, prepared, context = prepare(Create(**spec), self.user, [{"value": "allowed-image", "ide": "jupyter"}])
        self.assertEqual(prepared["workspaceId"], "research")
        self.assertEqual(context.namespace, "research-ns")

    def test_owner_without_workspace_access_denied(self):
        db = Mock()
        db.get.return_value = SimpleNamespace(owner="alice", workspace_id="research", state="RUNNING")
        with self.assertRaises(HTTPException):
            owned(db, "nb", Principal("alice", set()))

    def test_saved_namespace_survives_mapping_change(self):
        db = Mock()
        db.get.return_value = SimpleNamespace(owner="alice", workspace_id="research", state="RUNNING", namespace="old-ns")
        self.assertEqual(owned(db, "nb", self.user).namespace, "old-ns")

    def test_listing_filters_workspace_and_owner(self):
        with patch("app.endpoint.notebook.session_factory") as factory:
            db = factory.return_value.__enter__.return_value
            db.scalars.return_value.all.return_value = []
            self.assertEqual(listing("research", self.user), [])
            statement = db.scalars.call_args.args[0]
            params = statement.compile().params
            self.assertIn("research", params.values())
            self.assertIn("alice", params.values())

    def test_reconciler_uses_saved_namespace(self):
        row = test_notebook.row("STOPPED")
        row.namespace = "old-ns"
        cluster = Mock()
        cluster.get.return_value = {"metadata": {}}
        cluster.pods.return_value = []
        from app.notebook.service import reconcile
        reconcile(row, cluster)
        cluster.stop.assert_called_once_with("old-ns", row.id)


if __name__ == "__main__":
    unittest.main()
