import test_notebook
import unittest
from unittest.mock import patch, Mock
from app.core.config import config
from app.notebook.auth import Principal
from app.notebook.identity import git_author
from app.notebook.cluster import manifest


class IdentityTests(unittest.TestCase):
    def test_signed_profile(self):
        user=Principal("sub",set(),name="사용자",email="user@example.com")
        self.assertEqual(git_author(user),{"name":"사용자","email":"user@example.com","source":"JWT"})

    def test_iam_lookup(self):
        user=Principal("sub",set(),bearer_token="test-token")
        with patch.object(config,"NOTEBOOK_USERINFO_URL","https://iam/internal/users/me"), patch("app.notebook.identity.requests.get") as get:
            get.return_value.json.return_value={"username":"tester","email":"tester@example.com"}
            self.assertEqual(git_author(user)["source"],"IAM")
            self.assertEqual(get.call_args.kwargs["headers"]["Authorization"],"Bearer test-token")

    def test_fallback_explicit_and_stable(self):
        with patch.object(config,"NOTEBOOK_USERINFO_URL",""):
            result=git_author(Principal("local-tester",set()))
        self.assertEqual(result["source"],"SUBJECT_FALLBACK")
        self.assertTrue(result["email"].endswith("@users.wlm.invalid"))

    def test_manifest_configures_repo_not_global(self):
        spec=test_notebook.spec()
        spec["gitAuthor"]={"name":"Tester","email":"tester@example.com"}
        init=manifest("nb","ns",spec,"git-image")["spec"]["template"]["spec"]["initContainers"][0]
        self.assertIn('config --local user.name "$WLM_GIT_AUTHOR_NAME"',init["command"][2])
        self.assertEqual(init["command"][2].count('config --local user.email'),2)
        self.assertIn({"name":"WLM_GIT_AUTHOR_NAME","value":"Tester"},init["env"])
