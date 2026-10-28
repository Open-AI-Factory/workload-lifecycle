import test_notebook
import unittest

from app.notebook.gitlab_project import GitLabProject


def project(**raw):
    return GitLabProject({"id": 7, "path_with_namespace": "default/Repo", **raw})


class GitLabProjectTests(unittest.TestCase):
    def test_path_and_name_fall_back_to_full_path(self):
        self.assertEqual((project().path, project().name), ("Repo", "Repo"))
        named = project(path="repo", name="표시 이름")
        self.assertEqual((named.path, named.name, named.full_path), ("repo", "표시 이름", "default/Repo"))

    def test_empty_and_archived(self):
        self.assertTrue(project().is_empty)
        self.assertFalse(project(default_branch="main").is_empty)
        self.assertTrue(project(archived=True).is_archived)
        self.assertFalse(project().is_archived)

    def test_pending_deletion(self):
        self.assertTrue(project(marked_for_deletion_at="2026-10-14").is_pending_deletion)
        self.assertTrue(project(marked_for_deletion_on="2026-10-20").is_pending_deletion)
        self.assertTrue(project(path="old-deletion_scheduled-7").is_pending_deletion)   # 필드가 없어도 경로 패턴으로
        self.assertFalse(project(path="my-deletion_scheduled-9").is_pending_deletion)   # ID가 다르면 일반 이름
        self.assertFalse(project(path="repo").is_pending_deletion)


if __name__ == "__main__":
    unittest.main()
