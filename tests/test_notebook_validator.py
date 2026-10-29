import test_notebook
import unittest
from types import SimpleNamespace as S
from unittest.mock import patch

from fastapi import HTTPException

from app.core.config import config
from app.notebook.notebook.schema import Resources
from app.notebook.notebook.model import Notebook
from app.notebook.notebook.validator import (validate_access_ready, validate_action, validate_git_image, validate_launch,
                                    validate_notebook_found, validate_resource_limits)
from app.notebook.volume.validator import validate_volume_options


class RequestValidatorTests(unittest.TestCase):
    def detail(self, call):
        with self.assertRaises(HTTPException) as caught:
            call()
        return caught.exception.status_code, caught.exception.detail

    def test_resource_limits_use_larger_of_request_and_limit(self):
        with patch.object(config, "NOTEBOOK_MAX_CPU", 4), patch.object(config, "NOTEBOOK_MAX_MEMORY_GI", 8), patch.object(config, "NOTEBOOK_MAX_GPU", 1):
            validate_resource_limits(Resources(cpu=2, cpuLimit=4, memoryGi=8, gpu=1))
            for resources in (Resources(cpu=2, cpuLimit=5), Resources(memoryGi=4, memoryLimitGi=9), Resources(gpu=2)):
                self.assertEqual(self.detail(lambda: validate_resource_limits(resources)), (400, "RESOURCE_LIMIT_EXCEEDED"))

    def test_volume_options(self):
        with patch.object(config, "NOTEBOOK_STORAGE_CLASSES", ["rook-ceph-block"]):
            validate_volume_options([S(source="NEW", storageClass=None, kind="WORKSPACE", accessMode="ReadWriteOnce"),
                                     S(source="NEW", storageClass="rook-ceph-block", kind="DATA", accessMode="ReadOnlyMany")])
            self.assertEqual(self.detail(lambda: validate_volume_options([S(source="NEW", storageClass="bad", kind="DATA", accessMode="ReadWriteOnce")])),
                             (400, "STORAGE_CLASS_NOT_ALLOWED"))
            # EXISTING의 storageClass는 쓰지 않고 실제 PVC 값으로 저장하므로 검사하지 않는다
            validate_volume_options([S(source="EXISTING", storageClass="bad", kind="DATA", accessMode="ReadWriteOnce")])
            self.assertEqual(self.detail(lambda: validate_volume_options([S(source="NEW", storageClass=None, kind="WORKSPACE", accessMode="ReadOnlyMany")])),
                             (400, "WORKSPACE_MUST_BE_WRITABLE"))

    def test_git_image_required(self):
        validate_git_image("git")
        self.assertEqual(self.detail(lambda: validate_git_image("")), (400, "GIT_CONFIGURATION_INVALID"))


class ActionValidatorTests(unittest.TestCase):
    def row(self, operation="NONE", state="RUNNING"):
        return Notebook(id="nb", namespace="ns", state=state, operation=operation, desired_state="RUNNING",
                        spec={"volumes": [{"name": "code"}, {"name": "data"}]})

    def code(self, row, desired, policies=None, force=False):
        try:
            validate_action(row, desired, policies, force)
        except HTTPException as error:
            return error.status_code, error.detail
        return None

    def test_force_only_after_delete_failure(self):
        self.assertEqual(self.code(self.row(), "DELETED", force=True), (409, "FORCE_REQUIRES_DELETE_FAILURE"))
        self.assertIsNone(self.code(self.row("DELETE_FAILED"), "DELETED", force=True))

    def test_delete_rules(self):
        for operation in ("DELETING", "FORCE_DELETING"):
            self.assertEqual(self.code(self.row(operation), "DELETED"), (409, "NOTEBOOK_DELETION_IN_PROGRESS"))
        self.assertEqual(self.code(self.row(), "DELETED", {"nope": "DELETE"}), (400, "UNKNOWN_VOLUME"))
        self.assertIsNone(self.code(self.row("STARTING"), "DELETED", {"data": "DELETE"}))   # 진행 중인 시작도 삭제는 받음

    def test_start_stop_rules(self):
        for operation in ("DELETING", "FORCE_DELETING", "DELETE_FAILED"):
            self.assertEqual(self.code(self.row(operation), "RUNNING"), (409, "NOTEBOOK_DELETION_IN_PROGRESS"))
        self.assertEqual(self.code(self.row("STOPPING"), "RUNNING"), (409, "NOTEBOOK_OPERATION_IN_PROGRESS"))
        self.assertIsNone(self.code(self.row("FAILED"), "STOPPED"))

    def test_notebook_found(self):
        validate_notebook_found(self.row())
        for row in (None, self.row(state="DELETED")):
            with self.assertRaises(HTTPException) as caught:
                validate_notebook_found(row)
            self.assertEqual(caught.exception.detail, "NOTEBOOK_NOT_FOUND")


class LaunchValidatorTests(unittest.TestCase):
    def detail(self, call):
        with self.assertRaises(HTTPException) as caught:
            call()
        return caught.exception.status_code, caught.exception.detail

    def test_launch_requires_running_idle_and_same_ide(self):
        row = Notebook(id="nb", state="RUNNING", operation="NONE", spec={"ide": "jupyter"})
        validate_launch(row, "jupyter")
        self.assertEqual(self.detail(lambda: validate_launch(row, "vscode")), (400, "IDE_MISMATCH"))
        for state, operation in (("STOPPED", "NONE"), ("RUNNING", "STARTING")):
            busy = Notebook(id="nb", state=state, operation=operation, spec={"ide": "jupyter"})
            self.assertEqual(self.detail(lambda: validate_launch(busy, "vscode")), (409, "NOTEBOOK_NOT_READY"))   # 상태가 IDE보다 먼저

    def test_access_ready(self):
        validate_access_ready({"ready": True, "reasonCode": None})
        self.assertEqual(self.detail(lambda: validate_access_ready({"ready": False, "reasonCode": "NOTEBOOK_GATEWAY_NOT_CONFIGURED"})),
                         (503, "NOTEBOOK_GATEWAY_NOT_CONFIGURED"))
        self.assertEqual(self.detail(lambda: validate_access_ready({"ready": False, "reasonCode": "NOTEBOOK_ROUTE_NOT_READY"})),
                         (409, "NOTEBOOK_ROUTE_NOT_READY"))


if __name__ == "__main__":
    unittest.main()
