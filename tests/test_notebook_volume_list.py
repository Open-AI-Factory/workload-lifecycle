import test_notebook
import unittest
from unittest.mock import Mock
from types import SimpleNamespace as S
from app.notebook.workspace import WorkspaceContext
from app.notebook.volumes import list_volumes


class VolumeListTests(unittest.TestCase):
    def setUp(self):
        self.db,self.cluster=Mock(),Mock()
        self.ws=WorkspaceContext("default","ns")
        self.db.scalars.return_value.all.return_value=[]
        self.cluster.core.list_namespaced_pod.return_value.items=[]
        self.pvc=S(metadata=S(name="code",labels={"wlm-notebook":"nb-old"},deletion_timestamp=None),
                   status=S(phase="Bound",capacity={"storage":"10Gi"}),
                   spec=S(resources=S(requests={"storage":"10Gi"}),storage_class_name="rook-ceph-block",access_modes=["ReadWriteOnce"]))
        self.cluster.core.list_namespaced_persistent_volume_claim.return_value.items=[self.pvc]

    def listing(self):
        return list_volumes(self.db,self.ws,self.cluster)

    def test_lists_only_wlm_managed_pvcs(self):
        self.listing()
        kwargs=self.cluster.core.list_namespaced_persistent_volume_claim.call_args.kwargs
        self.assertEqual(kwargs["label_selector"],"wlm-notebook")

    def test_retained_pvc_is_reusable(self):
        self.assertTrue(self.listing()[0]["reusable"])

    def test_assigned_stopped_notebook_is_not_reusable(self):
        self.db.scalars.return_value.all.return_value=[S(id="nb",workspace_id="default",state="STOPPED",spec={"volumes":[{"name":"code","kind":"WORKSPACE"}]})]
        result=self.listing()[0]
        self.assertEqual(result["assignedNotebookIds"],["nb"])
        self.assertEqual(result["reasonCode"],"PVC_ALREADY_ASSIGNED")

    def test_unmanaged_pvc_hidden(self):
        self.pvc.metadata.labels={}
        self.assertEqual(self.listing(),[])

    def test_other_workspace_pvc_hidden(self):
        self.db.scalars.return_value.all.return_value=[S(id="nb",workspace_id="research",state="DELETED",spec={"volumes":[{"name":"code","kind":"WORKSPACE"}]})]
        self.assertEqual(self.listing(),[])

    def test_unmanaged_mount_blocks_reuse(self):
        self.cluster.core.list_namespaced_pod.return_value.items=[S(spec=S(volumes=[S(persistent_volume_claim=S(claim_name="code"))]))]
        self.assertEqual(self.listing()[0]["reasonCode"],"PVC_IN_USE")

    def test_terminating_blocks_reuse(self):
        self.pvc.metadata.deletion_timestamp="now"
        self.assertEqual(self.listing()[0]["state"],"Terminating")
