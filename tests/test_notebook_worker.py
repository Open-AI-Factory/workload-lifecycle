import test_notebook
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

from app.core.config import config
from app.notebook.model import Notebook
from app.notebook.reconcile.worker import sync_once


def notebook(operation="CREATING", desired="RUNNING", started_seconds_ago=0):
    return Notebook(id="nb-1", namespace="ns", spec={}, desired_state=desired, state="PENDING", operation=operation,
                    policies={}, conditions=[],
                    operation_started_at=datetime.now(timezone.utc) - timedelta(seconds=started_seconds_ago))


class NotebookModelTests(unittest.TestCase):
    def test_mark_failed_depends_on_desired_state(self):
        row = notebook()
        row.mark_failed("X")
        self.assertEqual((row.operation, row.error), ("FAILED", "X"))
        row = notebook(operation="DELETING", desired="DELETED")
        row.mark_failed("Y")
        self.assertEqual((row.operation, row.error), ("DELETE_FAILED", "Y"))

    def test_operation_timed_out(self):
        self.assertTrue(notebook(started_seconds_ago=301).operation_timed_out(300))
        self.assertFalse(notebook(started_seconds_ago=10).operation_timed_out(300))
        self.assertFalse(notebook(operation="NONE", started_seconds_ago=10_000).operation_timed_out(300))


class SyncOnceTests(unittest.TestCase):
    def run_sync(self, rows, locked=True):
        db, client = Mock(), Mock()
        db.scalar.return_value = locked
        db.scalars.return_value.all.return_value = rows
        with patch("app.notebook.reconcile.worker.session_factory") as factory, \
                patch("app.notebook.reconcile.worker.reconcile") as reconcile:
            factory.return_value.__enter__.return_value = db
            sync_once(client)
        return db, reconcile

    def test_skips_when_other_pod_holds_lock(self):
        db, reconcile = self.run_sync([notebook()], locked=False)
        db.scalars.assert_not_called()
        reconcile.assert_not_called()
        db.commit.assert_not_called()

    def test_lock_uses_named_key(self):
        db, _ = self.run_sync([])
        self.assertEqual(db.scalar.call_args.args[1], {"key": 72010908})

    def test_marks_timeout_after_reconcile(self):
        slow, fresh = notebook(started_seconds_ago=config.NOTEBOOK_OPERATION_TIMEOUT + 1), notebook()
        db, reconcile = self.run_sync([slow, fresh])
        self.assertEqual(reconcile.call_count, 2)
        self.assertEqual((slow.operation, slow.error), ("FAILED", "OPERATION_TIMEOUT"))
        self.assertEqual(fresh.operation, "CREATING")
        db.commit.assert_called_once()


if __name__ == "__main__":
    unittest.main()
