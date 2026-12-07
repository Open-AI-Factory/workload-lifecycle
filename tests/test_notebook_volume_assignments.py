import test_notebook
import unittest

from app.notebook.volume.assignments import PvcAssignments


def assignments():
    return PvcAssignments(kinds={"mine": "WORKSPACE"}, other_workspace_names={"theirs"},
                          notebook_ids={"mine": ["nb-1", "nb-other"]}, workspace_notebook_ids=["nb-1", "nb-2"])


class PvcAssignmentsTests(unittest.TestCase):
    def test_visibility(self):
        a = assignments()
        self.assertTrue(a.is_visible("mine", False))
        self.assertFalse(a.is_visible("theirs", True))
        self.assertTrue(a.is_visible("unknown", True))     # 기록 없는 PVC는 기본 워크스페이스에서만
        self.assertFalse(a.is_visible("unknown", False))

    def test_assigned_ids_expose_only_this_workspace(self):
        a = assignments()
        self.assertTrue(a.is_assigned("mine"))
        self.assertEqual(a.visible_notebook_ids("mine"), ["nb-1"])
        self.assertFalse(a.is_assigned("theirs"))
        self.assertEqual(a.kind_of("mine"), "WORKSPACE")
        self.assertIsNone(a.kind_of("theirs"))


if __name__ == "__main__":
    unittest.main()
