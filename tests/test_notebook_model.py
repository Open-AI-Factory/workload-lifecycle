import test_notebook
import unittest

from app.notebook.notebook.model import Notebook


def notebook(state="RUNNING", operation="NONE", desired="RUNNING", spec=None):
    return Notebook(id="nb", namespace="ns", state=state, operation=operation, desired_state=desired, spec=spec or {})


class NotebookStateTests(unittest.TestCase):
    def test_ready_only_when_running_idle_and_wanted_running(self):
        self.assertTrue(notebook().is_ready)
        self.assertFalse(notebook(state="PENDING").is_ready)
        self.assertFalse(notebook(operation="STARTING").is_ready)
        self.assertFalse(notebook(desired="STOPPED").is_ready)

    def test_status_prefers_operation_over_state(self):
        def status(state, operation):
            return notebook(state=state, operation=operation).status
        self.assertEqual(status("RUNNING", "STOPPING"), "STOPPING")
        self.assertEqual(status("RUNNING", "FAILED"), "FAILED")             # 중지 실패: state는 아직 RUNNING
        self.assertEqual(status("STOPPED", "DELETE_FAILED"), "DELETE_FAILED")
        self.assertEqual(status("RUNNING", "FORCE_DELETING"), "DELETING")   # 강제 삭제도 DELETING
        self.assertEqual(status("PENDING", "CREATING"), "CREATING")
        self.assertEqual(status("RUNNING", "NONE"), "RUNNING")
        self.assertEqual(status("STOPPED", "NONE"), "STOPPED")
        self.assertEqual(status("PENDING", "NONE"), "PENDING")

    def test_route_ready_from_last_reconcile(self):
        self.assertTrue(notebook(spec={"accessRoutingReady": True}).is_route_ready)
        self.assertFalse(notebook(spec={}).is_route_ready)

    def test_request_delete_keeps_policies_unless_given(self):
        row = notebook(operation="FAILED")
        row.policies, row.error = {"code": "RETAIN"}, "OLD"
        row.request_delete(None, force=False)
        self.assertEqual((row.policies, row.operation, row.desired_state, row.error), ({"code": "RETAIN"}, "DELETING", "DELETED", None))
        row.request_delete({"code": "DELETE"}, force=True)
        self.assertEqual((row.policies, row.operation), ({"code": "DELETE"}, "FORCE_DELETING"))

    def test_request_state(self):
        row = notebook(operation="NONE")
        row.request_state("STOPPED")
        self.assertEqual((row.operation, row.desired_state), ("STOPPING", "STOPPED"))
        row.request_state("RUNNING")
        self.assertEqual((row.operation, row.desired_state), ("STARTING", "RUNNING"))
        self.assertIsNotNone(row.operation_started_at)


if __name__ == "__main__":
    unittest.main()
