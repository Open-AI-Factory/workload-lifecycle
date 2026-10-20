import test_notebook
import unittest
from types import SimpleNamespace as S
from unittest.mock import Mock
from fastapi import HTTPException
from kubernetes.client.exceptions import ApiException
from app.notebook.volumes import validate_volumes


class VolumePreflightTests(unittest.TestCase):
    def setUp(self):
        self.db, self.cluster = Mock(), Mock()
        self.db.scalars.return_value.all.return_value = []
        self.cluster.core.list_namespaced_pod.return_value.items = []
        self.cluster.core.read_namespaced_persistent_volume_claim.side_effect = ApiException(status=404)
        self.spec = {"volumes": [{"name": "code", "source": "NEW"}]}

    def check_error(self, expected):
        with self.assertRaises(HTTPException) as caught:
            validate_volumes(self.db, "test", self.spec, self.cluster)
        self.assertEqual(caught.exception.detail, expected)

    def test_assigned_even_without_pod(self):
        self.db.scalars.return_value.all.return_value = [S(spec=self.spec)]
        self.check_error("PVC_ALREADY_ASSIGNED")
        self.cluster.core.list_namespaced_pod.assert_not_called()

    def test_mounted_by_unmanaged_pod(self):
        self.cluster.core.list_namespaced_pod.return_value.items = [S(spec=S(volumes=[S(persistent_volume_claim=S(claim_name="code"))]))]
        self.check_error("PVC_IN_USE")

    def test_new_name_exists(self):
        self.cluster.core.read_namespaced_persistent_volume_claim.side_effect = None
        self.cluster.core.read_namespaced_persistent_volume_claim.return_value = S(metadata=S(deletion_timestamp=None))
        self.check_error("PVC_ALREADY_EXISTS")

    def test_existing_missing(self):
        self.spec["volumes"][0]["source"] = "EXISTING"
        self.check_error("PVC_NOT_FOUND")

    def test_existing_unmanaged_pvc_denied(self):
        self.spec["volumes"][0]["source"] = "EXISTING"
        self.cluster.core.read_namespaced_persistent_volume_claim.side_effect = None
        self.cluster.core.read_namespaced_persistent_volume_claim.return_value = S(metadata=S(deletion_timestamp=None, labels={}))
        self.check_error("PVC_ACCESS_DENIED")

    def test_existing_managed_pvc_allowed(self):
        self.spec["volumes"][0]["source"] = "EXISTING"
        self.cluster.core.read_namespaced_persistent_volume_claim.side_effect = None
        self.cluster.core.read_namespaced_persistent_volume_claim.return_value = S(metadata=S(deletion_timestamp=None, labels={"wlm-notebook": "nb-old"}))
        validate_volumes(self.db, "test", self.spec, self.cluster)

    def test_available_preflight_does_not_write(self):
        validate_volumes(self.db, "test", self.spec, self.cluster)
        self.db.add.assert_not_called()
        self.db.commit.assert_not_called()
        self.cluster.core.create_namespaced_persistent_volume_claim.assert_not_called()
