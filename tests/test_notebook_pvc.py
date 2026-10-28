import test_notebook
import unittest
from types import SimpleNamespace as S

from app.notebook.k8s.labels import NOTEBOOK_LABEL
from app.notebook.volume.pvc import NotebookPvc


def pvc(labels=None, deleting=None):
    return NotebookPvc(S(metadata=S(name="code", labels=labels, deletion_timestamp=deleting)))


class NotebookPvcTests(unittest.TestCase):
    def test_label_value_is_owner(self):
        self.assertEqual(NOTEBOOK_LABEL, "wlm-notebook")   # 이미 만들어진 리소스의 라벨이라 값이 바뀌면 안 됨
        owned = pvc({NOTEBOOK_LABEL: "nb-1"})
        self.assertEqual((owned.name, owned.owner), ("code", "nb-1"))
        self.assertTrue(owned.is_created_by_wlm)
        self.assertTrue(owned.is_owned_by("nb-1"))
        self.assertFalse(owned.is_owned_by("nb-2"))

    def test_unmanaged(self):
        for labels in (None, {}, {"app": "x"}):
            self.assertIsNone(pvc(labels).owner)
            self.assertFalse(pvc(labels).is_created_by_wlm)
        self.assertFalse(pvc({NOTEBOOK_LABEL: ""}).is_created_by_wlm)   # 라벨 값이 비어 있으면 WLM이 만든 것으로 보지 않음

    def test_terminating(self):
        self.assertTrue(pvc(deleting="now").is_terminating)
        self.assertFalse(pvc().is_terminating)

    def test_state_and_storage(self):
        bound = NotebookPvc(S(metadata=S(name="code", labels={}, deletion_timestamp=None),
                              status=S(phase="Bound", capacity={"storage": "10Gi"}),
                              spec=S(resources=S(requests={"storage": "5Gi"}), storage_class_name="sc", access_modes=None)))
        self.assertEqual((bound.state, bound.is_bound, bound.capacity, bound.requested_storage, bound.access_modes),
                         ("Bound", True, "10Gi", "5Gi", []))
        unknown = NotebookPvc(S(metadata=S(deletion_timestamp=None), status=S(phase=None)))
        self.assertEqual(unknown.state, "Unknown")
        terminating = NotebookPvc(S(metadata=S(deletion_timestamp="now"), status=S(phase="Bound")))
        self.assertEqual((terminating.state, terminating.is_bound), ("Terminating", False))


if __name__ == "__main__":
    unittest.main()
