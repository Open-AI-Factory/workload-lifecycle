import test_notebook
import unittest

from app.notebook.notebook.model import Notebook
from app.notebook.gitlab.spec import GitSpec
from app.notebook.notebook.spec import NotebookSpec


def stored_spec():
    """prepare를 거쳐 DB에 저장되는 형태 (test_notebook.spec + 생성 시 채우는 Git 필드)"""
    spec = test_notebook.spec()
    spec["resources"]["cpuLimit"] = 2
    spec["volumes"][1].update(accessMode="ReadOnlyMany", storageClass="rook-ceph-block")
    spec["git"].update(credentialSecret="nb-git", pushEnabled=True, groupPath="default", createIfMissing=True,
                       createGroupIfMissing=True, tokenAccessLevel=30, tokenTtlDays=7)
    spec["gitAuthor"] = {"name": "wlm", "email": "wlm@users.wlm.invalid", "source": "CONFIG"}
    return spec


class NotebookSpecTests(unittest.TestCase):
    def test_top_level_and_resources(self):
        spec = NotebookSpec(stored_spec())
        self.assertEqual((spec.display_name, spec.ide, spec.image, spec.description), ("test", "jupyter", "allowed-image", None))
        resources = spec.resources
        self.assertEqual((resources.cpu, resources.cpu_limit, resources.memory_gi, resources.memory_limit_gi), (1, 2, 2, 2))
        self.assertEqual((resources.gpu, resources.shared_memory), (0, False))
        self.assertEqual(spec.git_author["source"], "CONFIG")
        self.assertFalse(spec.access_routing_ready)

    def test_volumes(self):
        spec = NotebookSpec(stored_spec())
        code, data = spec.volumes
        self.assertEqual((code.name, code.is_workspace, code.is_new, code.mount_path, code.is_read_only, code.size_gi, code.storage_class),
                         ("code", True, True, "/home/jovyan", False, 10, None))
        self.assertEqual((data.is_workspace, data.is_read_only, data.storage_class), (False, True, "rook-ceph-block"))
        self.assertEqual(spec.workspace_volume.name, "code")
        self.assertEqual(spec.volume_names, {"code", "data"})

    def test_git(self):
        git = NotebookSpec(stored_spec()).git
        self.assertEqual((git.is_new, git.project_name, git.project_path, git.directory, git.ref, git.project_id),
                         (True, "project", "default/project", "project", "main", None))
        self.assertEqual((git.credential_secret, git.push_enabled, git.group_path, git.create_if_missing, git.create_group_if_missing),
                         ("nb-git", True, "default", True, True))
        self.assertEqual((git.token_access_level, git.token_ttl_days), (30, 7))

    def test_missing_git_and_optional_fields(self):
        spec = stored_spec()
        del spec["git"], spec["gitAuthor"]
        self.assertIsNone(NotebookSpec(spec).git)               # 미리보기 등 Git을 저장하지 않은 spec
        self.assertIsNone(NotebookSpec({**spec, "git": {}}).git)
        self.assertIsNone(NotebookSpec(spec).git_author)
        self.assertEqual(NotebookSpec({}).volumes, [])

    def test_model_exposes_spec(self):
        row = Notebook(id="nb", spec={**stored_spec(), "accessRoutingReady": True})
        self.assertTrue(row.notebook_spec.access_routing_ready)
        self.assertEqual(row.notebook_spec.git.project_path, "default/project")



class SpecWithTests(unittest.TestCase):
    """with_*는 원본을 바꾸지 않고 새 dict를 담은 새 객체를 돌려준다 (JSON 컬럼 변경 감지·키 순서 유지)"""

    def test_returns_new_spec_and_keeps_original(self):
        raw = {"displayName": "n", "volumes": [{"name": "a"}], "workspaceId": "default"}
        spec = NotebookSpec(raw)
        changed = spec.with_volumes([{"name": "b"}])
        self.assertEqual(raw["volumes"], [{"name": "a"}])
        self.assertIsNot(changed.raw, raw)
        self.assertEqual(list(changed.raw), ["displayName", "volumes", "workspaceId"])   # 기존 키 위치 유지
        self.assertEqual(changed.volume_names, {"b"})

    def test_new_keys_are_added_at_the_end(self):
        spec = NotebookSpec({"displayName": "n"}).with_git({"projectName": "r"}).with_git_author({"name": "a"})
        self.assertEqual(list(spec.raw), ["displayName", "git", "gitAuthor"])
        self.assertTrue(NotebookSpec({}).with_access_routing_ready(True).access_routing_ready)

    def test_git_with_project(self):
        git = GitSpec({"projectName": "r", "ref": None})
        recorded = git.with_project(7, "main")
        self.assertEqual((recorded.project_id, recorded.ref), (7, "main"))
        self.assertIsNone(git.project_id)


if __name__ == "__main__":
    unittest.main()
