import test_notebook
import unittest
from types import SimpleNamespace as S
from unittest.mock import Mock
from fastapi import HTTPException
from app.notebook.k8s.exception import NotebookApiException
from app.notebook.notebook.spec import NotebookSpec
from app.notebook.volume.pvc import NotebookPvc
from app.notebook import volume_service


class VolumePreflightTests(unittest.TestCase):
    def setUp(self):
        self.db, self.client = Mock(), Mock()
        self.enterContext(test_notebook.use_session(self.db))
        self.db.scalars.return_value.all.return_value = []
        self.client.mounted_pvc_names.return_value = set()
        self.client.notebook_pvc_names.return_value = set()
        self.client.read_pvc.return_value = None
        self.spec = {"volumes": [{"name": "code", "source": "NEW", "kind": "DATA", "accessMode": "ReadWriteOnce", "sizeGi": 10}]}

    def check_error(self, expected):
        with self.assertRaises(HTTPException) as caught:
            volume_service.prepare_volumes("test", NotebookSpec(self.spec).volumes, self.client)
        self.assertEqual(caught.exception.detail, expected)

    def test_assigned_even_without_pod(self):
        self.db.scalars.return_value.all.return_value = [S(notebook_spec=NotebookSpec(self.spec))]
        self.check_error("PVC_ALREADY_ASSIGNED")
        self.client.mounted_pvc_names.assert_not_called()

    def test_referenced_by_other_notebook_cr(self):
        self.client.notebook_pvc_names.return_value = {"code"}       # 정지된 Notebook의 CR이 참조 중
        self.check_error("PVC_ALREADY_ASSIGNED")
        self.client.mounted_pvc_names.assert_not_called()

    def test_mounted_by_unmanaged_pod(self):
        self.client.mounted_pvc_names.return_value = {"code"}
        self.check_error("PVC_IN_USE")

    def test_new_name_exists(self):
        self.client.read_pvc.return_value = NotebookPvc(S(metadata=S(deletion_timestamp=None)))
        self.check_error("PVC_ALREADY_EXISTS")

    def test_existing_missing(self):
        self.spec["volumes"][0]["source"] = "EXISTING"
        self.check_error("PVC_NOT_FOUND")

    def test_existing_unmanaged_pvc_denied(self):
        self.spec["volumes"][0]["source"] = "EXISTING"
        self.client.read_pvc.return_value = NotebookPvc(S(metadata=S(deletion_timestamp=None, labels={})))
        self.check_error("PVC_ACCESS_DENIED")

    def existing_pvc(self, access_modes, capacity="50Gi", storage_class="rook-ceph-block"):
        return NotebookPvc(S(metadata=S(deletion_timestamp=None, labels={"wlm-notebook": "nb-old"}),
                             status=S(phase="Bound", capacity={"storage": capacity}),
                             spec=S(resources=S(requests={"storage": "50Gi"}), storage_class_name=storage_class,
                                    access_modes=access_modes)))

    def test_new_volume_saved_as_requested(self):
        self.assertEqual(volume_service.prepare_volumes("test", NotebookSpec(self.spec).volumes, self.client), self.spec["volumes"])

    def test_existing_saved_with_actual_pvc_values(self):
        # 요청은 기본값(10Gi·RWO·StorageClass 없음)이어도 실제 PVC의 용량·StorageClass·쓰기 모드로 저장한다
        self.spec["volumes"][0]["source"] = "EXISTING"
        self.client.read_pvc.return_value = self.existing_pvc(["ReadWriteMany"])
        [saved] = volume_service.prepare_volumes("test", NotebookSpec(self.spec).volumes, self.client)
        self.assertEqual((saved["sizeGi"], saved["storageClass"], saved["accessMode"]), (50, "rook-ceph-block", "ReadWriteMany"))
        self.assertEqual((saved["name"], saved["kind"], saved["source"]), ("code", "DATA", "EXISTING"))

    def test_existing_read_only_request_kept(self):
        # ReadOnlyMany 요청은 읽기 전용 마운트 의도라 PVC 모드와 상관없이 그대로 둔다
        self.spec["volumes"][0].update(source="EXISTING", accessMode="ReadOnlyMany")
        self.client.read_pvc.return_value = self.existing_pvc(["ReadWriteOnce"])
        [saved] = volume_service.prepare_volumes("test", NotebookSpec(self.spec).volumes, self.client)
        self.assertEqual(saved["accessMode"], "ReadOnlyMany")

    def test_existing_without_writable_mode_rejected_for_write(self):
        self.spec["volumes"][0]["source"] = "EXISTING"
        self.client.read_pvc.return_value = self.existing_pvc(["ReadOnlyMany"])
        with self.assertRaises(HTTPException) as caught:
            volume_service.prepare_volumes("test", NotebookSpec(self.spec).volumes, self.client)
        self.assertEqual((caught.exception.status_code, caught.exception.detail), (400, "PVC_ACCESS_MODE_MISMATCH"))

    def test_terminating_reported_before_conflict_or_label(self):
        terminating = NotebookPvc(S(metadata=S(name="code", deletion_timestamp="now", labels={})))
        for source in ("NEW", "EXISTING"):
            self.spec["volumes"][0]["source"] = source
            self.client.read_pvc.return_value = terminating
            self.check_error("PVC_TERMINATING")

    def test_cluster_failure_is_503(self):
        self.client.read_pvc.side_effect = NotebookApiException()
        self.check_error("PVC_VALIDATION_UNAVAILABLE")

    def test_available_preflight_does_not_write(self):
        volume_service.prepare_volumes("test", NotebookSpec(self.spec).volumes, self.client)
        self.db.add.assert_not_called()
        self.db.commit.assert_not_called()
        self.client.create_notebook_cr.assert_not_called()
