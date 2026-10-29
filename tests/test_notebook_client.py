import test_notebook
import unittest
from types import SimpleNamespace as S
from unittest.mock import Mock, patch
from kubernetes.client.exceptions import ApiException
from kubernetes.config.config_exception import ConfigException
from app.core.config import config
from app.notebook.k8s.client import NotebookClient
from app.notebook.notebook.spec import NotebookSpec
from app.notebook.k8s.cr import STOP, NotebookCR
from app.notebook.k8s.pods import NotebookPods
from app.notebook.volume.pvc import NotebookPvc
from app.notebook.k8s.exception import NotebookApiException, NotebookConnectException


def make_client():
    client = object.__new__(NotebookClient)
    client._core, client._custom, client._discovery = Mock(), Mock(), Mock()
    return client


def pvc(labels=None, deleting=None):
    return S(metadata=S(labels=labels, deletion_timestamp=deleting))


class ConnectionTests(unittest.TestCase):
    def test_local_uses_token_with_own_api_client(self):
        with patch.object(config, "ENV", "local"), patch.object(config, "K8S_HOST", "https://k8s:6443"), \
                patch.object(config, "K8S_TOKEN", "t"), patch("app.notebook.k8s.client.k8s_config") as k8s_config:
            client = NotebookClient()
        cfg = client._core.api_client.configuration
        self.assertEqual(cfg.host, "https://k8s:6443")
        self.assertEqual(cfg.api_key, {"authorization": "t"})
        self.assertFalse(cfg.verify_ssl)
        k8s_config.load_incluster_config.assert_not_called()
        self.assertIs(client._core.api_client, client._custom.api_client)

    def test_incluster_outside_local(self):
        with patch.object(config, "ENV", "dev"), patch("app.notebook.k8s.client.k8s_config") as k8s_config:
            NotebookClient()
        k8s_config.load_incluster_config.assert_called_once()

    def test_config_failure_is_connect_exception(self):
        with patch.object(config, "ENV", "dev"), patch("app.notebook.k8s.client.k8s_config") as k8s_config:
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
        self.assertIsNone(client.get_notebook_cr("ns", "nb"))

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


class NotebookCRTests(unittest.TestCase):
    def test_get_returns_wrapped_cr_or_none(self):
        client = make_client()
        client._custom.get_namespaced_custom_object.return_value = {"metadata": {"annotations": {STOP: "now"}}}
        cr = client.get_notebook_cr("ns", "nb")
        self.assertIsInstance(cr, NotebookCR)
        self.assertTrue(cr.is_stopped)
        client._custom.get_namespaced_custom_object.side_effect = ApiException(status=404)
        self.assertIsNone(client.get_notebook_cr("ns", "nb"))

    def test_state_properties(self):
        self.assertFalse(NotebookCR({}).is_stopped)
        self.assertFalse(NotebookCR({"metadata": {"annotations": None}}).is_deleting)
        self.assertTrue(NotebookCR({"metadata": {"deletionTimestamp": "2026-10-22T00:00:00Z"}}).is_deleting)
        self.assertEqual(NotebookCR({"metadata": {"annotations": {"a": "b"}}}).annotations, {"a": "b"})


class NotebookPvcReferenceTests(unittest.TestCase):
    def test_cr_template_pvc_names(self):
        raw = {"spec": {"template": {"spec": {"volumes": [{"name": "code", "persistentVolumeClaim": {"claimName": "code"}},
                                                          {"name": "shm", "emptyDir": {}}]}}}}
        self.assertEqual(NotebookCR(raw).pvc_names, {"code"})
        self.assertEqual(NotebookCR({}).pvc_names, set())

    def test_notebook_pvc_names_includes_stopped_notebooks(self):
        client = make_client()
        stopped = {"metadata": {"annotations": {STOP: "now"}},
                   "spec": {"template": {"spec": {"volumes": [{"persistentVolumeClaim": {"claimName": "code"}}]}}}}
        external = {"spec": {"template": {"spec": {"volumes": [{"persistentVolumeClaim": {"claimName": "data"}}]}}}}
        client._custom.list_namespaced_custom_object.return_value = {"items": [stopped, external]}
        self.assertEqual(client.notebook_pvc_names("ns"), {"code", "data"})
        self.assertEqual(client._custom.list_namespaced_custom_object.call_args.kwargs["plural"], "notebooks")


class NotebookCommandTests(unittest.TestCase):
    """명령 메서드는 반환값이 없고 멱등이다 (이미 있음 409·이미 없음 404는 성공으로 봄)"""
    def setUp(self):
        self.client = make_client()
        self.spec = test_notebook.spec()
        self.spec.pop("git")

    def test_create_notebook_only_creates_cr(self):
        self.assertIsNone(self.client.create_notebook_cr("ns", "nb", NotebookSpec(self.spec), "git"))
        self.client._custom.create_namespaced_custom_object.assert_called_once()
        self.client._core.create_namespaced_persistent_volume_claim.assert_not_called()   # PVC 준비는 resources.py
        self.client._custom.create_namespaced_custom_object.side_effect = ApiException(status=409)
        self.client.create_notebook_cr("ns", "nb", NotebookSpec(self.spec), "git")                         # 이미 있음 → 무시
        self.client._custom.create_namespaced_custom_object.side_effect = ApiException(status=403)
        with self.assertRaises(NotebookApiException):
            self.client.create_notebook_cr("ns", "nb", NotebookSpec(self.spec), "git")

    def test_create_pvc_ignores_conflict(self):
        self.client._core.create_namespaced_persistent_volume_claim.side_effect = ApiException(status=409)
        self.assertIsNone(self.client.create_pvc("ns", {"metadata": {"name": "code"}}))

    def test_deletes_ignore_missing_and_return_nothing(self):
        self.client._core.delete_namespaced_persistent_volume_claim.side_effect = ApiException(status=404)
        self.client._core.delete_namespaced_secret.side_effect = ApiException(status=404)
        self.client._core.delete_namespaced_pod.side_effect = ApiException(status=404)
        self.client._custom.delete_namespaced_custom_object.side_effect = ApiException(status=404)
        self.assertIsNone(self.client.delete_pvc("ns", "code"))
        self.assertIsNone(self.client.delete_secret("ns", "nb-git"))
        self.assertIsNone(self.client.force_delete_pods("ns", ["nb-0"]))
        self.assertIsNone(self.client.delete_notebook_cr("ns", "nb"))

    def test_delete_pvc_requests_deletion(self):
        self.client.delete_pvc("ns", "code")
        self.client._core.delete_namespaced_persistent_volume_claim.assert_called_once_with("code", "ns", _request_timeout=(5, 30))
        self.client._core.read_namespaced_persistent_volume_claim.assert_not_called()   # 판단은 호출 쪽

    def test_delete_failure_is_wrapped(self):
        self.client._core.delete_namespaced_persistent_volume_claim.side_effect = ApiException(status=403)
        with self.assertRaises(NotebookApiException):
            self.client.delete_pvc("ns", "code")

    def test_custom_object_calls_use_named_arguments(self):
        self.client._custom.get_namespaced_custom_object.return_value = {}
        self.client.get_notebook_cr("ns", "nb")
        self.assertEqual(self.client._custom.get_namespaced_custom_object.call_args.kwargs,
                         {"group": "kubeflow.org", "version": "v1", "namespace": "ns", "plural": "notebooks", "name": "nb",
                          "_request_timeout": (5, 30)})
        self.client.create_notebook_cr("ns", "nb", NotebookSpec(self.spec), "git")
        create = self.client._custom.create_namespaced_custom_object.call_args.kwargs
        self.assertNotIn("name", create)
        self.assertEqual((create["plural"], create["body"]["kind"]), ("notebooks", "Notebook"))

    def test_read_pvc_wraps_or_none(self):
        self.client._core.read_namespaced_persistent_volume_claim.return_value = S(metadata=S(name="code", labels={"wlm-notebook": "nb"}, deletion_timestamp=None))
        pvc = self.client.read_pvc("ns", "code")
        self.assertIsInstance(pvc, NotebookPvc)
        self.assertEqual((pvc.name, pvc.owner), ("code", "nb"))

    def test_list_notebook_pods_wraps_items(self):
        self.client._core.list_namespaced_pod.return_value = S(items=[S(metadata=S(name="nb-0"))])
        pods = self.client.list_notebook_pods("ns", "nb")
        self.assertIsInstance(pods, NotebookPods)
        self.assertEqual(pods.names, ["nb-0"])

    def test_exists_notebook_pods_reads_one_pod(self):
        self.client._core.list_namespaced_pod.return_value = S(items=[S()])
        self.assertTrue(self.client.exists_notebook_pods("ns", "nb"))
        self.assertEqual(self.client._core.list_namespaced_pod.call_args.kwargs,
                         {"label_selector": "wlm-notebook=nb", "limit": 1, "_request_timeout": (5, 30)})
        self.client._core.list_namespaced_pod.return_value = S(items=[])
        self.assertFalse(self.client.exists_notebook_pods("ns", "nb"))

    def test_every_kubernetes_call_has_timeout(self):
        # 타임아웃이 없으면 API 서버가 응답하지 않을 때 reconcile 워커·API 요청이 무한정 멈춘다
        self.client._custom.get_namespaced_custom_object.return_value = {}
        self.client._custom.list_namespaced_custom_object.return_value = {}
        self.client._core.list_namespaced_pod.return_value = S(items=[])
        self.client._core.list_namespaced_persistent_volume_claim.return_value = S(items=[])
        calls = [lambda: self.client.get_notebook_cr("ns", "nb"),
                 lambda: self.client.create_notebook_cr("ns", "nb", NotebookSpec(self.spec), "git"),
                 lambda: self.client.set_stop_annotation("ns", "nb"),
                 lambda: self.client.clear_stop_annotation("ns", "nb"),
                 lambda: self.client.delete_notebook_cr("ns", "nb"),
                 lambda: self.client.list_notebook_pods("ns", "nb"),
                 lambda: self.client.exists_notebook_pods("ns", "nb"),
                 lambda: self.client.force_delete_pods("ns", ["pod"]),
                 lambda: self.client.is_route_ready("ns", "nb"),
                 lambda: self.client.read_pvc("ns", "code"),
                 lambda: self.client.list_wlm_pvcs("ns"),
                 lambda: self.client.notebook_pvc_names("ns"),
                 lambda: self.client.mounted_pvc_names("ns"),
                 lambda: self.client.create_pvc("ns", {}),
                 lambda: self.client.delete_pvc("ns", "code"),
                 lambda: self.client.read_secret("ns", "nb-git"),
                 lambda: self.client.create_secret("ns", {}),
                 lambda: self.client.delete_secret("ns", "nb-git"),
                 lambda: self.client.read_config_map("ns", "cm"),
                 lambda: self.client.list_config_maps("ns", "app=x")]
        for call in calls:
            call()
        made = [c for api in (self.client._core, self.client._custom, self.client._discovery)
                for c in api.mock_calls if c[0] and "." not in c[0]]
        self.assertGreaterEqual(len(made), len(calls))
        for name, _, kwargs in made:
            self.assertEqual(kwargs.get("_request_timeout"), (5, 30), name)

    def test_stop_and_start_toggle_annotation(self):
        self.client.set_stop_annotation("ns", "nb")
        self.client.clear_stop_annotation("ns", "nb")
        stop_body, start_body = [c.kwargs["body"] for c in self.client._custom.patch_namespaced_custom_object.call_args_list]
        self.assertTrue(stop_body["metadata"]["annotations"][STOP])
        self.assertIsNone(start_body["metadata"]["annotations"][STOP])


class RouteCheckTests(unittest.TestCase):
    def test_permission_error_logged_with_step(self):
        client = make_client()
        client._core.read_namespaced_service.return_value = S()
        client._discovery.list_namespaced_endpoint_slice.side_effect = ApiException(status=403)
        with self.assertLogs("app.notebook.k8s.client", level="WARNING") as logs:
            self.assertFalse(client.is_route_ready("ns", "nb"))
        self.assertIn("step=endpointslice status=403", logs.output[0])

    def test_ready_when_endpoint_and_virtual_service_match(self):
        client = make_client()
        client._discovery.list_namespaced_endpoint_slice.return_value = S(items=[S(endpoints=[S(conditions=S(ready=True))])])
        client._custom.get_namespaced_custom_object.return_value = {"spec": {"gateways": ["kubeflow/kubeflow-gateway"],
            "http": [{"match": [{"uri": {"prefix": "/notebook/ns/nb/"}}]}]}}
        self.assertTrue(client.is_route_ready("ns", "nb"))

    def test_no_ready_endpoint_skips_virtual_service(self):
        client = make_client()
        client._discovery.list_namespaced_endpoint_slice.return_value = S(items=[S(endpoints=[S(conditions=None), S(conditions=S(ready=False))])])
        self.assertFalse(client.is_route_ready("ns", "nb"))
        client._custom.get_namespaced_custom_object.assert_not_called()

    def test_virtual_service_without_gateway_is_not_ready(self):
        client = make_client()
        client._discovery.list_namespaced_endpoint_slice.return_value = S(items=[S(endpoints=[S(conditions=S(ready=True))])])
        client._custom.get_namespaced_custom_object.return_value = {"spec": {"gateways": [],
            "http": [{"match": [{"uri": {"prefix": "/notebook/ns/nb/"}}]}]}}
        self.assertFalse(client.is_route_ready("ns", "nb"))


if __name__ == "__main__":
    unittest.main()
