import test_notebook
import unittest
from unittest.mock import patch
from app.core.config import config
from app.notebook.gitlab.author import git_author
from app.notebook.notebook.spec import NotebookSpec
from app.notebook.k8s.manifest import notebook_cr_manifest


class IdentityTests(unittest.TestCase):
    def test_git_author_uses_server_config(self):
        with patch.object(config,"NOTEBOOK_GIT_AUTHOR_NAME","Tester"), patch.object(config,"NOTEBOOK_GIT_AUTHOR_EMAIL","tester@example.com"):
            self.assertEqual(git_author(),{"name":"Tester","email":"tester@example.com","source":"CONFIG"})

    def test_git_author_defaults(self):
        result=git_author()
        self.assertTrue(result["name"])
        self.assertTrue(result["email"].endswith("@users.wlm.invalid"))

    def test_manifest_configures_repo_not_global(self):
        spec=test_notebook.spec()
        spec["gitAuthor"]={"name":"Tester","email":"tester@example.com"}
        init=notebook_cr_manifest("nb", "ns", NotebookSpec(spec), "git-image")["spec"]["template"]["spec"]["initContainers"][0]
        self.assertIn('config --local user.name "$WLM_GIT_AUTHOR_NAME"',init["command"][2])
        self.assertEqual(init["command"][2].count('config --local user.email'),2)
        self.assertIn({"name":"WLM_GIT_AUTHOR_NAME","value":"Tester"},init["env"])
