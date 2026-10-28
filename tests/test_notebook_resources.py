import test_notebook
import unittest
from types import SimpleNamespace as S
from unittest.mock import Mock

from app.notebook.exception import NotebookOperationError
from app.notebook.gitlab.secret import GitCredentialSecret
from app.notebook.volume.pvc import NotebookPvc
from app.notebook.gitlab.provisioner import validate_git_secret
from app.notebook.volume.provisioner import delete_volumes, ensure_volumes


def pvc(owner=None, deleting=None, name="data"):
    return NotebookPvc(S(metadata=S(name=name, labels={"wlm-notebook": owner} if owner else {}, deletion_timestamp=deleting)))


def secret(owner, data):
    return GitCredentialSecret(S(metadata=S(labels={"wlm-notebook": owner}), data=data))


def row(volumes, policies=None, git=None):
    return S(id="nb", namespace="ns", policies=policies or {},
             spec={"volumes": volumes, **({"git": git} if git else {})})


def volume(name, source="NEW"):
    return {"name": name, "source": source, "accessMode": "ReadWriteOnce", "sizeGi": 10, "storageClass": "rook-ceph-block"}


class EnsureVolumesTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock()

    def code(self, r):
        with self.assertRaises(NotebookOperationError) as caught:
            ensure_volumes(r, self.client)
        return caught.exception.code

    def test_new_missing_pvc_created_with_managed_label(self):
        self.client.read_pvc.return_value = None
        ensure_volumes(row([volume("code"), volume("data")]), self.client)
        bodies = [c.args[1] for c in self.client.create_pvc.call_args_list]
        self.assertEqual([b["metadata"] for b in bodies],
                         [{"name": "code", "labels": {"wlm-notebook": "nb"}}, {"name": "data", "labels": {"wlm-notebook": "nb"}}])
        self.assertEqual(bodies[0]["spec"]["storageClassName"], "rook-ceph-block")
        self.assertEqual(bodies[0]["spec"]["resources"]["requests"]["storage"], "10Gi")

    def test_new_pvc_made_in_earlier_cycle_is_reused(self):
        self.client.read_pvc.return_value = pvc(owner="nb")
        ensure_volumes(row([volume("code")]), self.client)
        self.client.create_pvc.assert_not_called()

    def test_rejections(self):
        cases = [(volume("code", "EXISTING"), None, "PVC_NOT_FOUND"),
                 (volume("code", "EXISTING"), pvc(), "PVC_ACCESS_DENIED"),
                 (volume("code"), pvc(owner="other"), "PVC_ALREADY_EXISTS"),
                 (volume("code", "EXISTING"), pvc(owner="old", deleting="now"), "PVC_TERMINATING"),
                 # 삭제 중이면 이름 충돌·라벨보다 먼저 PVC_TERMINATING (잠시 후 재시도하면 되는 상황)
                 (volume("code"), pvc(owner="other", deleting="now"), "PVC_TERMINATING"),
                 (volume("code", "EXISTING"), pvc(deleting="now"), "PVC_TERMINATING")]
        for v, existing, expected in cases:
            self.client.read_pvc.return_value = existing
            self.assertEqual(self.code(row([v])), expected)
        self.client.create_pvc.assert_not_called()

    def test_existing_managed_pvc_accepted(self):
        self.client.read_pvc.return_value = pvc(owner="old-notebook")
        ensure_volumes(row([volume("code", "EXISTING")]), self.client)
        self.client.create_pvc.assert_not_called()


class GitSecretTests(unittest.TestCase):
    def test_rules(self):
        client = Mock()
        r = row([], git={"credentialSecret": "nb-git"})
        for found, expected in [(None, "GIT_CREDENTIAL_ACCESS_DENIED"),
                                 (secret("other", {"askpass": "x"}), "GIT_CREDENTIAL_ACCESS_DENIED"),
                                 (secret("nb", {}), "GIT_CREDENTIAL_INVALID")]:
            client.read_secret.return_value = found
            with self.assertRaises(NotebookOperationError) as caught:
                validate_git_secret(r, client)
            self.assertEqual(caught.exception.code, expected)
        client.read_secret.return_value = secret("nb", {"askpass": "x"})
        validate_git_secret(r, client)

    def test_no_git_is_noop(self):
        client = Mock()
        validate_git_secret(row([]), client)
        client.read_secret.assert_not_called()


class DeleteVolumesTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.client.mounted_pvc_names.return_value = set()
        self.row = row([volume("code"), volume("data")], policies={"data": "DELETE", "code": "RETAIN"})

    def test_only_delete_policy_and_returns_remaining(self):
        self.client.read_pvc.side_effect = lambda ns, name: pvc(owner="nb")
        self.assertEqual(delete_volumes(self.row, self.client), ["data"])
        self.client.delete_pvc.assert_called_once_with("ns", "data")
        self.client.read_pvc.assert_called_once_with("ns", "data")    # RETAIN은 조회도 안 함

    def test_gone_is_done(self):
        self.client.read_pvc.return_value = None
        self.assertEqual(delete_volumes(self.row, self.client), [])
        self.client.delete_pvc.assert_not_called()
        self.client.mounted_pvc_names.assert_not_called()

    def test_terminating_is_waited_not_redeleted(self):
        self.client.read_pvc.return_value = pvc(owner="nb", deleting="now")
        self.assertEqual(delete_volumes(self.row, self.client), ["data"])
        self.client.delete_pvc.assert_not_called()

    def test_unsafe_pvc_never_deleted(self):
        for existing, mounted, expected in [(pvc(), set(), "PVC_ACCESS_DENIED"), (pvc(owner="nb"), {"data"}, "PVC_IN_USE")]:
            self.client.read_pvc.return_value = existing
            self.client.mounted_pvc_names.return_value = mounted
            with self.assertRaises(NotebookOperationError) as caught:
                delete_volumes(self.row, self.client)
            self.assertEqual(caught.exception.code, expected)
        self.client.delete_pvc.assert_not_called()


if __name__ == "__main__":
    unittest.main()
