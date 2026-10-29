import test_notebook
import unittest
from unittest.mock import Mock
from types import SimpleNamespace as S
from fastapi import HTTPException
from app.notebook.k8s.exception import NotebookApiException
from app.notebook.workspace import WorkspaceContext
from app.notebook.volume.pvc import NotebookPvc
from app.notebook.notebook.model import Notebook
from app.notebook import volume_service


class VolumeListTests(unittest.TestCase):
    def setUp(self):
        self.db,self.client=Mock(),Mock()
        self.enterContext(test_notebook.use_session(self.db))
        self.ws=WorkspaceContext("default","ns")
        self.db.scalars.return_value.all.return_value=[]
        self.client.mounted_pvc_names.return_value = set()
        self.client.notebook_pvc_names.return_value = set()
        self.pvc=S(metadata=S(name="code",labels={"wlm-notebook":"nb-old"},deletion_timestamp=None),
                   status=S(phase="Bound",capacity={"storage":"10Gi"}),
                   spec=S(resources=S(requests={"storage":"10Gi"}),storage_class_name="rook-ceph-block",access_modes=["ReadWriteOnce"]))
        self.client.list_wlm_pvcs.return_value=[NotebookPvc(self.pvc)]

    def listing(self):
        return volume_service.list_volumes(self.ws,self.client)

    def test_lists_only_wlm_managed_pvcs(self):
        self.listing()
        self.client.list_wlm_pvcs.assert_called_once_with("ns")

    def test_retained_pvc_is_reusable(self):
        self.assertTrue(self.listing()[0]["reusable"])

    def test_assigned_stopped_notebook_is_not_reusable(self):
        self.db.scalars.return_value.all.return_value=[Notebook(id="nb",workspace_id="default",state="STOPPED",spec={"volumes":[{"name":"code","kind":"WORKSPACE"}]})]
        result=self.listing()[0]
        self.assertEqual(result["assignedNotebookIds"],["nb"])
        self.assertEqual(result["reasonCode"],"PVC_ALREADY_ASSIGNED")

    def test_unmanaged_pvc_hidden(self):
        self.pvc.metadata.labels={}
        self.assertEqual(self.listing(),[])

    def test_other_workspace_pvc_hidden(self):
        self.db.scalars.return_value.all.return_value=[Notebook(id="nb",workspace_id="research",state="DELETED",spec={"volumes":[{"name":"code","kind":"WORKSPACE"}]})]
        self.assertEqual(self.listing(),[])

    def test_pvc_referenced_by_stopped_notebook_cr_not_reusable(self):
        self.client.notebook_pvc_names.return_value={"code"}
        result=self.listing()[0]
        self.assertEqual((result["reusable"],result["reasonCode"]),(False,"PVC_ALREADY_ASSIGNED"))
        self.assertEqual(result["assignedNotebookIds"],[])          # 다른 Notebook 이름은 노출하지 않음

    def test_unmanaged_mount_blocks_reuse(self):
        self.client.mounted_pvc_names.return_value={"code"}
        self.assertEqual(self.listing()[0]["reasonCode"],"PVC_IN_USE")

    def test_terminating_blocks_reuse(self):
        self.pvc.metadata.deletion_timestamp="now"
        self.assertEqual(self.listing()[0]["state"],"Terminating")

    def test_cluster_failure_is_503(self):
        self.client.list_wlm_pvcs.side_effect=NotebookApiException()
        with self.assertRaises(HTTPException) as caught:
            self.listing()
        self.assertEqual(caught.exception.detail,"PVC_LIST_UNAVAILABLE")
