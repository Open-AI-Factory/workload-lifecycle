import test_notebook  # shared test-only environment, configured before app import
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from fastapi import HTTPException
from app.notebook.image.mapper import to_image_options
from app.notebook import image_service
from app.notebook.notebook.spec import NotebookSpec
from app.notebook.k8s.manifest import notebook_cr_manifest
from app.notebook.k8s.exception import NotebookApiException
from app.notebook.gitlab.schema import Git
from app.notebook.gitlab.secret import GitCredentialSecret
from app.notebook.gitlab.provisioner import provision, cleanup
from app.gitlab.client import GitLabClient
from app.gitlab.client_exception import GitLabError
from app.core.config import config
from pydantic import ValidationError

CONFIG = '''spawnerFormDefaults:
  image:
    value: jupyter:v1
    options: [jupyter:v1, jupyter:v1]
  imageGroupOne:
    options: [vscode:v1]
'''


class IntegrationTests(unittest.TestCase):
    def test_catalog_groups_and_duplicates(self):
        result = to_image_options(CONFIG)
        self.assertEqual(len(result), 2)
        self.assertTrue(result[0]["default"])
        self.assertEqual(result[1]["ide"], "vscode")

    def test_invalid_catalog_is_not_allowed(self):
        with self.assertRaises(HTTPException):
            to_image_options("spawnerFormDefaults: {image: {options: bad}}")

    def test_configmap_ambiguity(self):
        client = Mock()
        cm = SimpleNamespace(data={"spawner_ui_config.yaml": CONFIG})
        client.list_config_maps.return_value = [cm, cm]
        with self.assertRaises(HTTPException):
            image_service.images(client)

    def test_configmap_loaded(self):
        client = Mock()
        client.list_config_maps.return_value = [SimpleNamespace(data={"spawner_ui_config.yaml": CONFIG})]
        self.assertEqual(image_service.images(client)[0]["value"], "jupyter:v1")
        client.list_config_maps.assert_called_once_with(config.NOTEBOOK_CONFIGMAP_NAMESPACE, config.NOTEBOOK_CONFIGMAP_SELECTOR)

    def test_named_configmap_is_read_directly(self):
        client = Mock()
        client.read_config_map.return_value = SimpleNamespace(data={"spawner_ui_config.yaml": CONFIG})
        with patch.object(config, "NOTEBOOK_CONFIGMAP_NAME", "spawner"):
            self.assertEqual(image_service.images(client)[0]["value"], "jupyter:v1")
        client.read_config_map.assert_called_once_with(config.NOTEBOOK_CONFIGMAP_NAMESPACE, "spawner")

    def test_configmap_failure_is_503(self):
        client = Mock()
        client.list_config_maps.side_effect = NotebookApiException()
        with self.assertRaises(HTTPException) as caught:
            image_service.images(client)
        self.assertEqual(caught.exception.detail, "NOTEBOOK_IMAGE_CATALOG_UNAVAILABLE")

    def test_managed_git_contract(self):
        self.assertEqual(Git(source="NEW", projectName="training").source, "NEW")
        self.assertEqual(set(Git.model_fields), {"source", "projectName"})   # 요청 필드는 두 개뿐
        with self.assertRaises(ValidationError):
            Git(source="NEW", projectName="training", repositoryUrl="https://example.com/repo.git")
        with self.assertRaises(ValidationError):
            Git(source="NEW", projectName="training", credentialSecret="s")

    def test_push_credentials_are_mounted_only_when_enabled(self):
        spec = test_notebook.spec()
        spec["git"].update(credentialSecret="project-secret", pushEnabled=True)
        pod = notebook_cr_manifest("nb", "ns", NotebookSpec(spec), "git-image")["spec"]["template"]["spec"]
        self.assertIn({"name": "GIT_ASKPASS", "value": "/git-auth/askpass"}, pod["containers"][0]["env"])
        self.assertTrue(any(m["name"] == "git-auth" for m in pod["containers"][0]["volumeMounts"]))

    def test_project_lookup_before_create(self):
        api = object.__new__(GitLabClient)
        api.base = "https://git.example.com"
        api.request = Mock(return_value={"id": 7, "path_with_namespace": "team/repo", "http_url_to_repo": "https://git.example.com/team/repo.git"})
        self.assertEqual(api.ensure_project("team/repo", True)["id"], 7)
        self.assertEqual(api.request.call_count, 1)

    def test_missing_project_without_create(self):
        api = object.__new__(GitLabClient)
        api.base = "https://git.example.com"
        api.request = Mock(return_value=None)
        with self.assertRaises(GitLabError):
            api.ensure_project("team/repo", False)

    def test_provision_secret_not_token_in_spec(self):
        row = test_notebook.row("RUNNING")
        row.spec["git"].update(projectName="repo", projectPath="team/repo", createIfMissing=True, credentialSecret="nb-git")
        client, api = Mock(), Mock()
        client.read_secret.return_value = None
        api.ensure_group.return_value = {"id": 2}
        api.ensure_project.return_value = {"id": 7}
        api.project_token.return_value = {"id": 9, "token": "test-project-token", "expires_at": "2099-01-01"}
        with patch.object(config, "GITLAB_NOTEBOOK_TOKEN_ACCESS_LEVEL", 30), patch.object(config, "GITLAB_NOTEBOOK_TOKEN_TTL_DAYS", 7):
            provision(row, client, api)
        body = client.create_secret.call_args.args[1]
        self.assertEqual(body["stringData"]["token"], "test-project-token")
        self.assertNotIn("test-project-token", str(row.spec))

    def test_cleanup_revokes_token_not_repository(self):
        row = test_notebook.row("DELETED")
        row.spec["git"].update(projectName="repo", credentialSecret="nb-git")
        client, api = Mock(), Mock()
        client.read_secret.return_value = GitCredentialSecret(SimpleNamespace(metadata=SimpleNamespace(
            labels={"wlm-notebook": row.id, "gitlab-project": "7"}, annotations={"gitlab-token-id": "9"})))
        cleanup(row, client, api)
        api.revoke.assert_called_once_with(7, 9)
        client.delete_secret.assert_called_once_with("test", "nb-git")


if __name__ == "__main__":
    unittest.main()
