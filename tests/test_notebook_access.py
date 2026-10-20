import test_notebook
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from app.core.config import config
from app.notebook.access import access_info


class AccessTests(unittest.TestCase):
    def setUp(self):
        self.row=SimpleNamespace(id="nb-test", namespace="ns", state="RUNNING", operation="NONE", desired_state="RUNNING", spec={"accessRoutingReady":True})
        p=patch.object(config,"NOTEBOOK_PUBLIC_BASE_URL","http://gateway:31080")
        p.start()
        self.addCleanup(p.stop)

    def test_ready_includes_login_and_direct_url(self):
        result=access_info(self.row)
        self.assertTrue(result["ready"])
        self.assertEqual(result["url"],"http://gateway:31080/notebook/ns/nb-test/")
        self.assertIn("/oauth2/start?rd=",result["loginUrl"])

    def test_stopped_hides_urls(self):
        self.row.state="STOPPED"
        self.assertIsNone(access_info(self.row)["url"])

    def test_missing_route_is_not_ready(self):
        self.row.spec={}
        self.assertEqual(access_info(self.row)["reasonCode"],"NOTEBOOK_ROUTE_NOT_READY")

    def test_missing_gateway_hides_url(self):
        with patch.object(config,"NOTEBOOK_PUBLIC_BASE_URL",""):
            result=access_info(self.row)
        self.assertFalse(result["ready"])
        self.assertIsNone(result["loginUrl"])
        self.assertEqual(result["reasonCode"],"NOTEBOOK_GATEWAY_NOT_CONFIGURED")
