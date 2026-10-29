import test_notebook
import unittest

from fastapi import HTTPException

from app.gitlab.client_exception import GitLabError
from app.notebook.exception import unavailable_as_503


class UnavailableAs503Tests(unittest.TestCase):
    def test_failure_becomes_503_without_cause_detail(self):
        @unavailable_as_503("PVC_LIST_UNAVAILABLE")
        def broken():
            raise RuntimeError("upstream body with secret")
        with self.assertRaises(HTTPException) as caught:
            broken()
        self.assertEqual((caught.exception.status_code, caught.exception.detail), (503, "PVC_LIST_UNAVAILABLE"))
        self.assertIsNone(caught.exception.__cause__)

    def test_only_listed_errors_are_converted(self):
        @unavailable_as_503("GITLAB_UNAVAILABLE", errors=(GitLabError,))
        def other_failure():
            raise ValueError()
        with self.assertRaises(ValueError):
            other_failure()

    def test_http_exception_passes_through(self):
        @unavailable_as_503("PVC_LIST_UNAVAILABLE")
        def rejected():
            raise HTTPException(409, "PVC_IN_USE")
        with self.assertRaises(HTTPException) as caught:
            rejected()
        self.assertEqual(caught.exception.detail, "PVC_IN_USE")

    def test_return_value_and_name_kept(self):
        @unavailable_as_503("X")
        def ok():
            return 1
        self.assertEqual((ok(), ok.__name__), (1, "ok"))


if __name__ == "__main__":
    unittest.main()
