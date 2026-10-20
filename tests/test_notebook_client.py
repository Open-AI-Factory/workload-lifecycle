import test_notebook
import unittest
from types import SimpleNamespace as S
from unittest.mock import Mock, patch
from kubernetes.client.exceptions import ApiException
from kubernetes.config.config_exception import ConfigException
from app.core.config import config
from app.notebook.client import NotebookClient, STOP
from app.notebook.client_exception import NotebookApiException, NotebookConnectException


def make_client():
    client = object.__new__(NotebookClient)
    client._core, client._custom, client._discovery = Mock(), Mock(), Mock()
    return client


def pvc(labels=None, deleting=None):
    return S(metadata=S(labels=labels, deletion_timestamp=deleting))


class ConnectionTests(unittest.TestCase):
    def test_local_uses_token_with_own_api_client(self):
        with patch.object(config, "ENV", "local"), patch.object(config, "K8S_HOST", "https://k8s:6443"), \
                patch.object(config, "K8S_TOKEN", "t"), patch("app.notebook.client.k8s_config") as k8s_config:
            client = NotebookClient()
        cfg = client._core.api_client.configuration
        self.assertEqual(cfg.host, "https://k8s:6443")
        self.assertEqual(cfg.api_key, {"authorization": "t"})
        self.assertFalse(cfg.verify_ssl)
        k8s_config.load_incluster_config.assert_not_called()
        self.assertIs(client._core.api_client, client._custom.api_client)

    def test_incluster_outside_local(self):
        with patch.object(config, "ENV", "dev"), patch("app.notebook.client.k8s_config") as k8s_config:
            NotebookClient()
        k8s_config.load_incluster_config.assert_called_once()

    def test_config_failure_is_connect_exception(self):
        with patch.object(config, "ENV", "dev"), patch("app.notebook.client.k8s_config") as k8s_config:
            k8s_config.load_incluster_config.side_effect = ConfigException("no service account")
            with self.assertRaises(NotebookConnectException):
                NotebookClient()


class ErrorWrappingTests(unittest.TestCase):
    def test_not_found_returns_none(self):
        client = make_client()
        client._core.read_namespaced_secret.side_effect = ApiException(status=404)
        client._core.read_namespaced_persistent_volume_claim.side_effect = ApiException(status=404)
        client._custom.get_namespaced_custom_object.side_effect = ApiException(status=404)
        self.assertIsNone(client.read_secret("ns", "s"))
        self.assertIsNone(client.read_pvc("ns", "p"))
        self.assertIsNone(client.get_notebook("ns", "nb"))

    def test_other_status_wrapped_without_upstream_body(self):
        client = make_client()
        error = ApiException(status=500)
        error.body = "fake-secret-body"
        client._core.read_namespaced_secret.side_effect = error
        with self.assertRaises(NotebookApiException) as caught:
            client.read_secret("ns", "s")
        self.assertNotIn("fake-secret-body", caught.exception.message)
        self.assertIs(caught.exception.__cause__, error)

    def test_connection_error_wrapped(self):
        client = make_client()
        client._core.list_namespaced_pod.side_effect = OSError("connection refused")
        with self.assertRaises(NotebookApiException):
            client.mounted_pvc_names("ns")

    def test_route_check_failure_is_not_ready(self):
        client = make_client()
        client._core.read_namespaced_service.side_effect = ApiException(status=404)
        self.assertFalse(client.is_route_ready("ns", "nb"))


class NotebookResourceTests(unittest.TestCase):
    def setUp(self):
        self.client = make_client()
        self.client._custom.get_namespaced_custom_object.side_effect = ApiException(status=404)
        self.client._core.read_namespaced_persistent_volume_claim.side_effect = ApiException(status=404)
        self.spec = test_notebook.spec()
        self.spec.pop("git")
        for v in self.spec["volumes"]:
            v.update(source="NEW", accessMode="ReadWriteOnce", sizeGi=10)

    def test_existing_cr_is_noop(self):
        self.client._custom.get_namespaced_custom_object.side_effect = None
        self.client._custom.get_namespaced_custom_object.return_value = {"metadata": {}}
        self.client.create_notebook("ns", "nb", self.spec, "git")
        self.client._custom.create_namespaced_custom_object.assert_not_called()

    def test_new_pvcs_created_with_managed_label_then_cr(self):
        self.client.create_notebook("ns", "nb", self.spec, "git")
        bodies = [c.args[1] for c in self.client._core.create_namespaced_persistent_volume_claim.call_args_list]
        self.assertEqual([b["metadata"]["labels"] for b in bodies], [{"wlm-notebook": "nb"}] * 2)
        self.client._custom.create_namespaced_custom_object.assert_called_once()

    def test_existing_unmanaged_pvc_rejected(self):
        self.spec["volumes"][0]["source"] = "EXISTING"
        self.client._core.read_namespaced_persistent_volume_claim.side_effect = [pvc(labels={}), ApiException(status=404)]
        with self.assertRaises(NotebookApiException) as caught:
            self.client.create_notebook("ns", "nb", self.spec, "git")
        self.assertEqual(str(caught.exception.__cause__), "PVC_ACCESS_DENIED")
        self.client._custom.create_namespaced_custom_object.assert_not_called()

    def test_existing_missing_pvc_rejected(self):
        self.spec["volumes"][0]["source"] = "EXISTING"
        with self.assertRaises(NotebookApiException):
            self.client.create_notebook("ns", "nb", self.spec, "git")
        self.client._core.create_namespaced_persistent_volume_claim.assert_not_called()

    def test_secret_of_other_notebook_rejected(self):
        self.spec["git"] = {"credentialSecret": "nb-git", "repositoryUrl": "https://g/r.git", "ref": "main", "directory": "p"}
        self.client._core.read_namespaced_secret.return_value = S(metadata=S(labels={"wlm-notebook": "other"}), data={"askpass": "x"})
        with self.assertRaises(NotebookApiException):
            self.client.create_notebook("ns", "nb", self.spec, "git")
        self.client._core.create_namespaced_persistent_volume_claim.assert_not_called()

    def test_stop_and_start_toggle_annotation(self):
        self.client.stop_notebook("ns", "nb")
        self.client.start_notebook("ns", "nb")
        stop_body, start_body = [c.args[-1] for c in self.client._custom.patch_namespaced_custom_object.call_args_list]
        self.assertTrue(stop_body["metadata"]["annotations"][STOP])
        self.assertIsNone(start_body["metadata"]["annotations"][STOP])

    def test_delete_missing_cr_is_ignored(self):
        self.client._custom.delete_namespaced_custom_object.side_effect = ApiException(status=404)
        self.client.delete_notebook("ns", "nb")


class PvcDeleteTests(unittest.TestCase):
    def setUp(self):
        self.client = make_client()
        self.client._core.list_namespaced_pod.return_value.items = []

    def test_missing_pvc_is_done(self):
        self.client._core.read_namespaced_persistent_volume_claim.side_effect = ApiException(status=404)
        self.assertTrue(self.client.delete_pvc("ns", "code"))

    def test_unmanaged_pvc_not_deleted(self):
        self.client._core.read_namespaced_persistent_volume_claim.return_value = pvc(labels={})
        with self.assertRaises(NotebookApiException):
            self.client.delete_pvc("ns", "code")
        self.client._core.delete_namespaced_persistent_volume_claim.assert_not_called()

    def test_mounted_pvc_not_deleted(self):
        self.client._core.read_namespaced_persistent_volume_claim.return_value = pvc(labels={"wlm-notebook": "nb"})
        self.client._core.list_namespaced_pod.return_value.items = [S(spec=S(volumes=[S(persistent_volume_claim=S(claim_name="code"))]))]
        with self.assertRaises(NotebookApiException):
            self.client.delete_pvc("ns", "code")
        self.client._core.delete_namespaced_persistent_volume_claim.assert_not_called()

    def test_managed_pvc_delete_requested(self):
        self.client._core.read_namespaced_persistent_volume_claim.return_value = pvc(labels={"wlm-notebook": "nb"})
        self.assertFalse(self.client.delete_pvc("ns", "code"))
        self.client._core.delete_namespaced_persistent_volume_claim.assert_called_once_with("code", "ns")


if __name__ == "__main__":
    unittest.main()
