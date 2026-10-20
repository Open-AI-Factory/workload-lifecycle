import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock
from notebook_test_bootstrap import configure

configure()

os.environ.update(ENV="prod", DB_HOST="localhost", DB_USER_NAME="test", DB_PASSWORD="test",
                  DB_DATABASE_NAME="test", KFP_HOST="localhost", KFP_PORT="8888",
                  JWT_SECRET_KEY="test-key-only", JWT_ALGORITHM="HS256")

from pydantic import ValidationError
from app.notebook.schema import Create, Resources, Git
from app.notebook.cluster import manifest
from app.notebook.service import reconcile


def spec():
    return Create(displayName="test", image="allowed-image", volumes=[
        {"kind": "WORKSPACE", "name": "code", "mountPath": "/home/jovyan"},
        {"kind": "DATA", "name": "data", "mountPath": "/data"}],
        git={"repositoryUrl": "https://git.example.com/group/project.git"}).model_dump(exclude_none=True)


def row(desired):
    s = spec()
    return SimpleNamespace(id="nb-test", namespace="test", spec=s, desired_state=desired,
                           state="RUNNING", operation="DELETING", policies={"data": "DELETE"})


class NotebookTests(unittest.TestCase):
    def test_limits(self):
        with self.assertRaises(ValidationError):
            Resources(cpu=2, cpuLimit=1)
        with self.assertRaises(ValidationError):
            Resources(gpu=-1)

    def test_git_credentials_rejected(self):
        with self.assertRaises(ValidationError):
            Git(repositoryUrl="https://token@git.example.com/repo.git")

    def test_workspace_required(self):
        with self.assertRaises(ValidationError):
            Create(displayName="test", image="image", volumes=[])

    def test_manifest_gpu_and_git_isolation(self):
        s = spec()
        s["resources"]["gpu"] = 2
        s["git"]["credentialSecret"] = "git-secret"
        pod = manifest("nb-test", "test", s, "git-image")["spec"]["template"]["spec"]
        self.assertEqual(pod["containers"][0]["resources"]["limits"]["nvidia.com/gpu"], "2")
        self.assertFalse(any(m["name"] == "git-auth" for m in pod["containers"][0]["volumeMounts"]))
        self.assertIn('if [ -d "$target/.git" ]; then', pod["initContainers"][0]["command"][2])

    def test_stop_never_deletes_pvc(self):
        r = row("STOPPED")
        cluster = Mock()
        cluster.get.return_value = {}
        cluster.pods.return_value = []
        reconcile(r, cluster)
        self.assertEqual(r.state, "STOPPED")
        cluster.delete_pvc.assert_not_called()

    def test_delete_waits_for_pods(self):
        r = row("DELETED")
        cluster = Mock()
        cluster.get.return_value = {"metadata": {}}
        cluster.pods.return_value = [object()]
        reconcile(r, cluster)
        cluster.stop.assert_called_once()
        cluster.delete.assert_not_called()
        cluster.delete_pvc.assert_not_called()

    def test_delete_only_selected_volume(self):
        r = row("DELETED")
        cluster = Mock()
        cluster.get.return_value = None
        cluster.pods.return_value = []
        cluster.delete_pvc.return_value = True
        reconcile(r, cluster)
        cluster.delete_pvc.assert_called_once_with("test", "data")
        self.assertEqual(r.state, "DELETED")

    def test_worker_runs_sync_until_stopped(self):
        from unittest.mock import patch
        from app.notebook.service import worker
        stop = Mock()
        stop.is_set.side_effect = [False, False, True]
        with patch("app.notebook.service.Cluster") as cluster_cls, patch("app.notebook.service.sync_once") as sync:
            worker(stop)
        cluster_cls.assert_called_once()
        self.assertEqual(sync.call_count, 2)
        self.assertEqual(stop.wait.call_count, 2)

    def test_worker_recreates_cluster_after_failure(self):
        from unittest.mock import patch
        from app.notebook.service import worker
        stop = Mock()
        stop.is_set.side_effect = [False, False, True]
        with patch("app.notebook.service.Cluster") as cluster_cls, patch("app.notebook.service.sync_once", side_effect=[RuntimeError("down"), None]):
            with self.assertLogs("app.notebook.service", level="WARNING"):
                worker(stop)
        self.assertEqual(cluster_cls.call_count, 2)

    def test_start_worker_stops_on_event(self):
        from unittest.mock import patch
        from app.notebook.service import start_worker
        with patch("app.notebook.service.Cluster"), patch("app.notebook.service.sync_once"):
            stop, thread = start_worker()
            self.assertTrue(thread.daemon)
            stop.set()
            thread.join(timeout=5)
        self.assertFalse(thread.is_alive())

    def test_restart_uses_same_spec(self):
        r = row("RUNNING")
        r.operation = "STARTING"
        cluster = Mock()
        cluster.get.return_value = None
        reconcile(r, cluster)
        self.assertEqual(cluster.create.call_args.args[2]["volumes"][0]["name"], "code")


if __name__ == "__main__":
    unittest.main()
