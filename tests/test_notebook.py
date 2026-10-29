import os
import unittest
from contextlib import ExitStack
from importlib import import_module
from types import SimpleNamespace
from unittest.mock import Mock, patch
from notebook_test_bootstrap import configure

configure()

os.environ.update(ENV="prod", DB_HOST="localhost", DB_USER_NAME="test", DB_PASSWORD="test",
                  DB_DATABASE_NAME="test", KFP_HOST="localhost", KFP_PORT="8888",
                  JWT_SECRET_KEY="test-key-only", JWT_ALGORITHM="HS256")

from pydantic import ValidationError
from app.notebook.gitlab.schema import Git
from app.notebook.notebook.schema import Create, Resources
from app.notebook.notebook.spec import NotebookSpec
from app.notebook.k8s.manifest import notebook_cr_manifest
from app.notebook.reconcile.reconciler import reconcile
from app.notebook.k8s.cr import NotebookCR
from app.notebook.notebook.model import Notebook
from app.notebook.k8s.pods import NotebookPods
from app.notebook.volume.pvc import NotebookPvc


# 전역 session을 쓰는 곳: Repository들과 트랜잭션 데코레이터
_SESSION_USERS = ("app.notebook.notebook.repository", "app.notebook.volume.repository", "app.notebook.gitlab.repository",
                  "app.core.db.transactional")


def use_session(db):
    """테스트용: 전역 session 대신 db(Mock)를 쓰게 한다. with 문이나 start()/addCleanup으로 쓴다"""
    stack = ExitStack()
    for module in _SESSION_USERS:
        # app.core.db.transactional은 패키지에서 같은 이름의 함수로 가려져 있어 모듈 객체로 패치한다
        stack.enter_context(patch.object(import_module(module), "session", db))
    return stack


def body(git=None):
    """생성 요청 본문 (Create 입력 그대로)"""
    return {"displayName": "test", "image": "allowed-image", "volumes": [
        {"kind": "WORKSPACE", "name": "code", "mountPath": "/home/jovyan"},
        {"kind": "DATA", "name": "data", "mountPath": "/data"}],
        "git": {"source": "NEW", "projectName": "project"} if git is None else git}


def spec():
    """prepare를 거친 저장 spec 형태 (manifest·reconcile 테스트용)"""
    s = Create(**body()).model_dump(exclude_none=True)
    s["git"].update(projectPath="default/project", repositoryUrl="https://git.example.com/default/project.git", ref="main", directory="project")
    return s


def row(desired):
    s = spec()
    return Notebook(id="nb-test", namespace="test", spec=s, desired_state=desired,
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
        pod = notebook_cr_manifest("nb-test", "test", NotebookSpec(s), "git-image")["spec"]["template"]["spec"]
        self.assertEqual(pod["containers"][0]["resources"]["limits"]["nvidia.com/gpu"], "2")
        self.assertFalse(any(m["name"] == "git-auth" for m in pod["containers"][0]["volumeMounts"]))
        self.assertIn('if [ -d "$target/.git" ]; then', pod["initContainers"][0]["command"][2])

    def test_stop_never_deletes_pvc(self):
        r = row("STOPPED")
        client = Mock()
        client.get_notebook_cr.return_value = NotebookCR({})
        client.exists_notebook_pods.return_value = False
        reconcile(r, client)
        self.assertEqual(r.state, "STOPPED")
        client.delete_pvc.assert_not_called()

    def test_delete_waits_for_pods(self):
        r = row("DELETED")
        client = Mock()
        client.get_notebook_cr.return_value = NotebookCR({"metadata": {}})
        client.list_notebook_pods.return_value = NotebookPods([object()])
        reconcile(r, client)
        client.set_stop_annotation.assert_called_once()
        client.delete_notebook_cr.assert_not_called()
        client.delete_pvc.assert_not_called()

    def test_force_delete_shortens_pod_grace_only(self):
        r = row("DELETED")
        r.operation = "FORCE_DELETING"
        client = Mock()
        client.get_notebook_cr.return_value = NotebookCR({"metadata": {}})
        client.list_notebook_pods.return_value = NotebookPods([SimpleNamespace(metadata=SimpleNamespace(name="nb-test-0"))])
        reconcile(r, client)
        client.delete_notebook_cr.assert_called_once_with("test", "nb-test")
        client.force_delete_pods.assert_called_once_with("test", ["nb-test-0"])
        client.delete_pvc.assert_not_called()

    def test_stopped_cr_is_restarted_when_pods_gone(self):
        from app.notebook.k8s.cr import STOP
        r = row("RUNNING")
        r.operation = "STARTING"
        client = Mock()
        client.get_notebook_cr.return_value = NotebookCR({"metadata": {"annotations": {STOP: "now"}}})
        client.exists_notebook_pods.return_value = False
        client.mounted_pvc_names.return_value = {"other-pvc"}
        client.list_notebook_pods.return_value = NotebookPods([])
        reconcile(r, client)
        client.clear_stop_annotation.assert_called_once_with("test", "nb-test")

    def test_restart_rejected_when_pvc_mounted_by_other_pod(self):
        # 중지된 동안 WLM 밖 Pod가 PVC를 마운트했으면 재시작하지 않는다 (Multi-Attach·동시 쓰기 방지)
        from app.notebook.k8s.cr import STOP
        from app.notebook import reconcile_service
        r = row("RUNNING")
        r.operation = "STARTING"
        client = Mock()
        client.get_notebook_cr.return_value = NotebookCR({"metadata": {"annotations": {STOP: "now"}}})
        client.exists_notebook_pods.return_value = False
        client.mounted_pvc_names.return_value = {"data"}
        reconcile_service._reconcile_one(r, client)
        client.clear_stop_annotation.assert_not_called()
        self.assertEqual((r.operation, r.error), ("FAILED", "PVC_IN_USE"))

    def test_restart_waits_while_previous_pod_remains(self):
        from app.notebook.k8s.cr import STOP
        r = row("RUNNING")
        r.operation = "STARTING"
        client = Mock()
        client.get_notebook_cr.return_value = NotebookCR({"metadata": {"annotations": {STOP: "now"}}})
        client.exists_notebook_pods.return_value = True
        reconcile(r, client)
        self.assertEqual(r.state, "PENDING")
        client.clear_stop_annotation.assert_not_called()

    def test_stop_waits_until_pods_gone(self):
        r = row("STOPPED")
        r.state = "RUNNING"
        client = Mock()
        client.get_notebook_cr.return_value = NotebookCR({})
        client.exists_notebook_pods.return_value = True
        reconcile(r, client)
        self.assertEqual(r.state, "RUNNING")

    def test_delete_only_selected_volume(self):
        r = row("DELETED")
        client = Mock()
        client.get_notebook_cr.return_value = None
        client.list_notebook_pods.return_value = NotebookPods([])
        client.mounted_pvc_names.return_value = set()
        pvc = NotebookPvc(SimpleNamespace(metadata=SimpleNamespace(name="data", labels={"wlm-notebook": "nb-test"}, deletion_timestamp=None)))
        client.read_pvc.side_effect = lambda ns, name: pvc if name == "data" else None
        with patch("app.notebook.reconcile.reconciler.cleanup") as cleanup:
            reconcile(r, client)                       # 1주기: 삭제 요청만 하고 대기
            client.delete_pvc.assert_called_once_with("test", "data")
            cleanup.assert_not_called()
            self.assertEqual(r.state, "RUNNING")
            client.read_pvc.side_effect = lambda ns, name: None
            reconcile(r, client)                       # 2주기: PVC가 사라졌으면 마무리
        client.delete_pvc.assert_called_once()
        cleanup.assert_called_once_with(r, client)   # PVC 정리 후 GitLab 토큰·Secret 정리
        self.assertEqual(r.state, "DELETED")

    def test_force_delete_without_pods_deletes_cr_once(self):
        r = row("DELETED")
        r.operation = "FORCE_DELETING"
        client = Mock()
        client.get_notebook_cr.return_value = NotebookCR({"metadata": {}})
        client.list_notebook_pods.return_value = NotebookPods([])
        reconcile(r, client)
        client.delete_notebook_cr.assert_called_once_with("test", "nb-test")
        client.read_pvc.assert_not_called()          # CR이 사라진 걸 확인하기 전엔 PVC로 넘어가지 않음

    def test_stop_annotation_is_not_rewritten_every_cycle(self):
        from app.notebook.k8s.cr import STOP
        for desired in ("STOPPED", "DELETED"):
            r = row(desired)
            client = Mock()
            client.get_notebook_cr.return_value = NotebookCR({"metadata": {"annotations": {STOP: "earlier"}}})
            client.list_notebook_pods.return_value = NotebookPods([object()])
            client.exists_notebook_pods.return_value = True
            reconcile(r, client)
            client.set_stop_annotation.assert_not_called()

    def test_deleting_cr_is_not_deleted_again(self):
        r = row("DELETED")
        client = Mock()
        client.get_notebook_cr.return_value = NotebookCR({"metadata": {"deletionTimestamp": "2026-10-22T00:00:00Z"}})
        client.list_notebook_pods.return_value = NotebookPods([])
        reconcile(r, client)
        client.delete_notebook_cr.assert_not_called()
        client.read_pvc.assert_not_called()

    def test_normal_delete_stops_then_deletes_cr_when_no_pods(self):
        r = row("DELETED")
        client = Mock()
        client.get_notebook_cr.return_value = NotebookCR({"metadata": {}})
        client.list_notebook_pods.return_value = NotebookPods([])
        reconcile(r, client)
        client.set_stop_annotation.assert_called_once_with("test", "nb-test")
        client.delete_notebook_cr.assert_called_once_with("test", "nb-test")
        client.read_pvc.assert_not_called()          # CR이 사라진 걸 확인한 다음 주기에 PVC 정리

    def test_force_delete_skips_stop_annotation(self):
        r = row("DELETED")
        r.operation = "FORCE_DELETING"
        client = Mock()
        client.get_notebook_cr.return_value = NotebookCR({"metadata": {}})
        client.list_notebook_pods.return_value = NotebookPods([])
        reconcile(r, client)
        client.set_stop_annotation.assert_not_called()     # 곧바로 CR을 지우므로 중지 annotation은 의미 없음
        client.delete_notebook_cr.assert_called_once()

    def test_force_delete_keeps_killing_pods_while_cr_terminates(self):
        pods = [SimpleNamespace(metadata=SimpleNamespace(name="nb-test-0"))]
        for cr in (NotebookCR({"metadata": {"deletionTimestamp": "2026-10-22T00:00:00Z"}}), None):
            r = row("DELETED")
            r.operation = "FORCE_DELETING"
            client = Mock()
            client.get_notebook_cr.return_value = cr
            client.list_notebook_pods.return_value = NotebookPods(pods)
            reconcile(r, client)
            client.force_delete_pods.assert_called_once_with("test", ["nb-test-0"])
            client.delete_notebook_cr.assert_not_called()
            client.read_pvc.assert_not_called()

    def test_running_records_ready_pod_and_route(self):
        from datetime import datetime, timezone
        ready = SimpleNamespace(type="Ready", status="True", reason=None, message=None,
                                last_transition_time=datetime(2026, 10, 22, tzinfo=timezone.utc))
        pod = SimpleNamespace(metadata=SimpleNamespace(deletion_timestamp=None), status=SimpleNamespace(conditions=[ready]))
        r = row("RUNNING")
        r.operation, r.error = "CREATING", "OLD"
        client = Mock()
        client.get_notebook_cr.return_value = NotebookCR({"metadata": {}})
        client.list_notebook_pods.return_value = NotebookPods([pod])
        client.is_route_ready.return_value = True
        reconcile(r, client)
        self.assertEqual((r.state, r.operation, r.error), ("RUNNING", "NONE", None))
        self.assertTrue(r.spec["accessRoutingReady"])
        self.assertEqual(r.conditions, [{"type": "Ready", "status": "TRUE", "reason": None, "message": None,
                                         "lastTransitionTime": "2026-10-22T00:00:00+00:00"}])

    def test_terminating_or_unready_pod_is_pending_without_route_check(self):
        ready = SimpleNamespace(type="Ready", status="True", reason=None, message=None, last_transition_time=None)
        not_ready = SimpleNamespace(type="Ready", status="False", reason="ContainersNotReady", message=None, last_transition_time=None)
        terminating = SimpleNamespace(metadata=SimpleNamespace(deletion_timestamp="now"), status=SimpleNamespace(conditions=[ready]))
        starting = SimpleNamespace(metadata=SimpleNamespace(deletion_timestamp=None), status=SimpleNamespace(conditions=[not_ready]))
        r = row("RUNNING")
        r.operation = "STARTING"
        client = Mock()
        client.get_notebook_cr.return_value = NotebookCR({"metadata": {}})
        client.list_notebook_pods.return_value = NotebookPods([terminating, starting])
        reconcile(r, client)
        self.assertEqual((r.state, r.operation), ("PENDING", "STARTING"))
        self.assertFalse(r.spec["accessRoutingReady"])
        client.is_route_ready.assert_not_called()

    def test_missing_cr_after_operation_finished_fails(self):
        r = row("RUNNING")
        r.operation = "NONE"
        client = Mock()
        client.get_notebook_cr.return_value = None
        with patch("app.notebook.reconcile.reconciler.provision") as provision:
            reconcile(r, client)
        self.assertEqual((r.state, r.operation, r.error), ("FAILED", "FAILED", "NOTEBOOK_RESOURCE_MISSING"))
        provision.assert_not_called()

    def test_worker_runs_sync_until_stopped(self):
        from unittest.mock import patch
        from app.notebook import reconcile_service
        from app.notebook.reconcile.worker import worker
        stop = Mock()
        stop.is_set.side_effect = [False, False, True]
        with patch("app.notebook.reconcile.worker.NotebookClient") as client_cls, patch.object(reconcile_service, "sync_once") as sync:
            worker(stop)
        client_cls.assert_called_once()
        self.assertEqual(sync.call_count, 2)
        self.assertEqual(stop.wait.call_count, 2)

    def test_worker_recreates_client_after_failure(self):
        from unittest.mock import patch
        from app.notebook import reconcile_service
        from app.notebook.reconcile.worker import worker
        stop = Mock()
        stop.is_set.side_effect = [False, False, True]
        with patch("app.notebook.reconcile.worker.NotebookClient") as client_cls, patch.object(reconcile_service, "sync_once", side_effect=[RuntimeError("down"), None]):
            with self.assertLogs("app.notebook.reconcile.worker", level="WARNING"):
                worker(stop)
        self.assertEqual(client_cls.call_count, 2)

    def test_start_worker_stops_on_event(self):
        from unittest.mock import patch
        from app.notebook import reconcile_service
        from app.notebook.reconcile.worker import start_worker
        with patch("app.notebook.reconcile.worker.NotebookClient"), patch.object(reconcile_service, "sync_once"):
            stop, thread = start_worker()
            self.assertTrue(thread.daemon)
            stop.set()
            thread.join(timeout=5)
        self.assertFalse(thread.is_alive())

    def test_restart_uses_same_spec(self):
        r = row("RUNNING")
        r.operation = "STARTING"
        client = Mock()
        client.get_notebook_cr.return_value = None
        events = []
        with patch("app.notebook.reconcile.reconciler.provision", side_effect=lambda *a: events.append("git")) as provision, \
                patch("app.notebook.reconcile.reconciler.validate_git_secret", side_effect=lambda *a: events.append("secret")), \
                patch("app.notebook.reconcile.reconciler.ensure_volumes", side_effect=lambda *a: events.append("pvc")):
            client.create_notebook_cr.side_effect = lambda *a: events.append("cr")
            reconcile(r, client)
        provision.assert_called_once_with(r, client)   # CR 생성 전에 GitLab 준비
        self.assertEqual(events, ["git", "secret", "pvc", "cr"])
        self.assertEqual(client.create_notebook_cr.call_args.args[2].volumes[0].name, "code")


if __name__ == "__main__":
    unittest.main()
