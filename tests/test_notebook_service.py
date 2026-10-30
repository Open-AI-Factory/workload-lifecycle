import test_notebook
import unittest
from types import SimpleNamespace as S
from unittest.mock import Mock, patch

from fastapi import HTTPException

from app.notebook.notebook.model import Notebook
from app.notebook.notebook.spec import NotebookSpec
from app.notebook import gitlab_service, notebook_service, volume_service


def called(db):
    """db(전역 session 대신 쓰는 Mock)에 호출된 메서드 이름 순서"""
    return [name for name, _, _ in db.mock_calls if "." not in name]


class CreateTransactionTests(unittest.TestCase):
    def test_lock_reserve_validate_save_in_one_transaction(self):
        db = Mock()
        spec = test_notebook.spec()
        workspace = S(namespace="test", workspace_id="default")
        with test_notebook.use_session(db), \
                patch.object(notebook_service, "prepare", return_value=("nb-1", NotebookSpec(spec), workspace)), \
                patch.object(gitlab_service, "reserve_project") as reserve, \
                patch.object(volume_service, "prepare_volumes", return_value=spec["volumes"]) as volumes:
            detail = notebook_service.create(S())
        self.assertEqual(detail["notebookId"], "nb-1")
        reserve.assert_called_once_with("default/project", None)
        volumes.assert_called_once()
        # 볼륨 잠금 → 저장(add·flush) → 커밋. 잠금은 커밋 때 풀리므로 커밋은 마지막에 한 번
        self.assertEqual(called(db), ["execute", "add", "flush", "commit"])
        self.assertEqual(db.execute.call_args.args[1], {"ns": "test"})


class ActionTransactionTests(unittest.TestCase):
    def row(self, operation="NONE"):
        return Notebook(id="nb-1", namespace="test", spec=test_notebook.spec(), desired_state="RUNNING",
                        state="RUNNING", operation=operation, policies={}, conditions=[])

    def test_lock_then_record_then_commit(self):
        db, row = Mock(), self.row()
        db.get.return_value = row
        with test_notebook.use_session(db):
            detail = notebook_service.action("nb-1", "STOPPED")
        self.assertEqual((row.desired_state, row.operation), ("STOPPED", "STOPPING"))
        self.assertEqual(detail["operationStatus"], "STOPPING")
        self.assertEqual(detail["status"], "STOPPING")
        self.assertNotIn("desiredState", detail)   # 목표 상태는 내부 컬럼, 응답에는 state·operationStatus만
        self.assertEqual(called(db), ["execute", "get", "commit"])   # FOR UPDATE 잠금이 조회보다 먼저

    def test_rejected_request_rolls_back(self):
        db = Mock()
        db.get.return_value = self.row(operation="STARTING")
        with test_notebook.use_session(db), self.assertRaises(HTTPException) as caught:
            notebook_service.action("nb-1", "STOPPED")
        self.assertEqual(caught.exception.detail, "NOTEBOOK_OPERATION_IN_PROGRESS")
        db.commit.assert_not_called()
        db.rollback.assert_called_once()


if __name__ == "__main__":
    unittest.main()
