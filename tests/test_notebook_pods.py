import test_notebook
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace as S

from app.notebook.k8s.pods import NotebookPods


def condition(type_="Ready", status="True", transition=None):
    return S(type=type_, status=status, reason=None, message=None, last_transition_time=transition)


def pod(name="nb-0", deleting=None, conditions=()):
    return S(metadata=S(name=name, deletion_timestamp=deleting), status=S(conditions=list(conditions)))


class NotebookPodsTests(unittest.TestCase):
    def test_bool_and_names(self):
        self.assertFalse(NotebookPods([]))
        pods = NotebookPods([pod("nb-0"), pod("nb-1")])
        self.assertTrue(pods)
        self.assertEqual(pods.names, ["nb-0", "nb-1"])

    def test_any_ready(self):
        self.assertTrue(NotebookPods([pod(conditions=[condition()])]).any_ready)
        self.assertFalse(NotebookPods([pod(conditions=[condition(status="False")])]).any_ready)
        self.assertFalse(NotebookPods([pod(conditions=[condition("ContainersReady")])]).any_ready)
        self.assertFalse(NotebookPods([pod(deleting="now", conditions=[condition()])]).any_ready)   # 종료 중 Pod 제외
        self.assertFalse(NotebookPods([S(metadata=S(name="x", deletion_timestamp=None), status=S(conditions=None))]).any_ready)
        self.assertTrue(NotebookPods([pod(deleting="now", conditions=[condition()]), pod(conditions=[condition()])]).any_ready)

    def test_conditions_from_all_pods(self):
        at = datetime(2026, 10, 22, tzinfo=timezone.utc)
        pods = NotebookPods([pod(conditions=[condition("PodScheduled", True, at)]), pod(conditions=[condition()])])
        self.assertEqual(pods.conditions, [
            {"type": "PodScheduled", "status": "TRUE", "reason": None, "message": None, "lastTransitionTime": "2026-10-22T00:00:00+00:00"},
            {"type": "Ready", "status": "TRUE", "reason": None, "message": None, "lastTransitionTime": None}])


if __name__ == "__main__":
    unittest.main()
