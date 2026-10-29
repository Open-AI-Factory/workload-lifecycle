import test_notebook
import unittest
from types import SimpleNamespace as S

from app.notebook.gitlab.secret import (ASKPASS_KEY, GITLAB_PROJECT_LABEL, TOKEN_EXPIRES_AT_ANNOTATION,
                                        TOKEN_ID_ANNOTATION, TOKEN_KEY, GitCredentialSecret)
from app.notebook.k8s.labels import NOTEBOOK_LABEL


def secret(labels=None, annotations=None, data=None):
    return GitCredentialSecret(S(metadata=S(labels=labels, annotations=annotations), data=data))


class GitCredentialSecretTests(unittest.TestCase):
    def test_key_names(self):
        # 이미 만들어진 Secret과 Pod의 askpass 스크립트(/git-auth/token)가 쓰는 이름이라 값이 바뀌면 안 됨
        self.assertEqual((GITLAB_PROJECT_LABEL, TOKEN_ID_ANNOTATION, TOKEN_EXPIRES_AT_ANNOTATION, ASKPASS_KEY, TOKEN_KEY),
                         ("gitlab-project", "gitlab-token-id", "gitlab-token-expires-at", "askpass", "token"))

    def test_owner_and_project(self):
        found = secret({NOTEBOOK_LABEL: "nb-1", GITLAB_PROJECT_LABEL: "7"})
        self.assertTrue(found.is_owned_by("nb-1"))
        self.assertFalse(found.is_owned_by("nb-2"))
        self.assertEqual(found.project_id, 7)
        self.assertTrue(found.is_for_project(7))
        self.assertFalse(found.is_for_project(8))
        self.assertIsNone(secret().owner)
        self.assertIsNone(secret().project_id)

    def test_data_keys(self):
        full = secret(data={ASKPASS_KEY: "x", TOKEN_KEY: "y"})
        self.assertTrue(full.has_askpass)
        self.assertTrue(full.has_token)
        for data in (None, {}, {ASKPASS_KEY: "", TOKEN_KEY: ""}):
            self.assertFalse(secret(data=data).has_askpass)
            self.assertFalse(secret(data=data).has_token)

    def test_token_id_must_be_positive_integer(self):
        self.assertEqual(secret(annotations={TOKEN_ID_ANNOTATION: "9"}).token_id, 9)
        for value in (None, "", "0", "-1", "abc", "1.5"):
            self.assertIsNone(secret(annotations={TOKEN_ID_ANNOTATION: value}).token_id)

    def test_revocable_needs_project_and_token_id(self):
        self.assertTrue(secret({GITLAB_PROJECT_LABEL: "7"}, {TOKEN_ID_ANNOTATION: "9"}).is_revocable)
        self.assertFalse(secret({GITLAB_PROJECT_LABEL: "7"}, {}).is_revocable)
        self.assertFalse(secret({}, {TOKEN_ID_ANNOTATION: "9"}).is_revocable)

    def test_expiry(self):
        self.assertFalse(secret(annotations={TOKEN_EXPIRES_AT_ANNOTATION: "2099-01-01"}).is_expired)
        self.assertTrue(secret(annotations={TOKEN_EXPIRES_AT_ANNOTATION: "2000-01-01"}).is_expired)
        broken = secret(annotations={TOKEN_EXPIRES_AT_ANNOTATION: "not-a-date"})
        self.assertIsNone(broken.expires_at)
        self.assertFalse(broken.is_expired)   # 만료일을 알 수 없는 경우는 expires_at으로 따로 판단


if __name__ == "__main__":
    unittest.main()
