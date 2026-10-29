import test_notebook
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from app.core.config import config
from app.notebook.notebook.mapper import to_notebook_access
from app.notebook.notebook.model import Notebook


class AccessTests(unittest.TestCase):
    def setUp(self):
        self.row=Notebook(id="nb-test", namespace="ns", state="RUNNING", operation="NONE", desired_state="RUNNING", spec={"accessRoutingReady":True})
        p=patch.object(config,"NOTEBOOK_PUBLIC_BASE_URL","http://gateway:31080")
        p.start()
        self.addCleanup(p.stop)

    def test_ready_includes_login_and_direct_url(self):
        result=to_notebook_access(self.row)
        self.assertTrue(result["ready"])
        self.assertEqual(result["url"],"http://gateway:31080/notebook/ns/nb-test/")
        self.assertIn("/oauth2/start?rd=",result["loginUrl"])

    def test_stopped_hides_urls(self):
        self.row.state="STOPPED"
        self.assertIsNone(to_notebook_access(self.row)["url"])

    def test_missing_route_is_not_ready(self):
        self.row.spec={}
        self.assertEqual(to_notebook_access(self.row)["reasonCode"],"NOTEBOOK_ROUTE_NOT_READY")

    def test_missing_gateway_hides_url(self):
        with patch.object(config,"NOTEBOOK_PUBLIC_BASE_URL",""):
            result=to_notebook_access(self.row)
        self.assertFalse(result["ready"])
        self.assertIsNone(result["loginUrl"])
        self.assertEqual(result["reasonCode"],"NOTEBOOK_GATEWAY_NOT_CONFIGURED")


class StartPathTests(unittest.TestCase):
    def setUp(self):
        p=patch.object(config,"NOTEBOOK_PUBLIC_BASE_URL","http://gateway:31080")
        p.start()
        self.addCleanup(p.stop)

    def row(self, ide="jupyter", mount="/home/jovyan", git={"directory": "project"}):
        spec={"accessRoutingReady":True, "ide":ide, "volumes":[{"kind":"DATA","mountPath":"/data"},{"kind":"WORKSPACE","mountPath":mount}]}
        if git is not None:
            spec["git"]=git
        return Notebook(id="nb-test", namespace="ns", state="RUNNING", operation="NONE", desired_state="RUNNING", spec=spec)

    def test_jupyter_opens_git_clone_directory(self):
        result=to_notebook_access(self.row())
        self.assertEqual(result["url"],"http://gateway:31080/notebook/ns/nb-test/lab/tree/project")
        # 로그인 후 이동 경로(rd)도 같은 위치
        self.assertEqual(result["loginUrl"],"http://gateway:31080/oauth2/start?rd=%2Fnotebook%2Fns%2Fnb-test%2Flab%2Ftree%2Fproject")

    def test_workspace_under_home_is_relative_to_jupyter_root(self):
        self.assertTrue(to_notebook_access(self.row(mount="/home/jovyan/work/"))["url"].endswith("/nb-test/lab/tree/work/project"))

    def test_falls_back_to_home(self):
        for row in (self.row(mount="/workspace"), self.row(mount="/home/jovyanx"), self.row(git=None), self.row(ide="vscode")):
            self.assertTrue(to_notebook_access(row)["url"].endswith("/notebook/ns/nb-test/"), row.spec)
