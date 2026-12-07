import test_notebook
import json
import unittest

from app.notebook.enums import Ide, NotebookDesiredState, NotebookOperation, NotebookState, ResourceSource, VolumeKind, VolumePolicy
from app.notebook.notebook.schema import Create, Delete


class EnumContractTests(unittest.TestCase):
    def test_values_match_stored_and_api_strings(self):
        # DB·spec JSON·API에 이미 저장/노출된 문자열과 같아야 한다 (값을 바꾸면 기존 데이터와 호환이 깨짐)
        self.assertEqual([e.value for e in NotebookState], ["PENDING", "RUNNING", "STOPPED", "FAILED", "DELETED"])
        self.assertEqual([e.value for e in NotebookDesiredState], ["RUNNING", "STOPPED", "DELETED"])
        self.assertEqual([e.value for e in NotebookOperation],
                         ["CREATING", "STARTING", "STOPPING", "DELETING", "FORCE_DELETING", "NONE", "FAILED", "DELETE_FAILED"])
        self.assertEqual([e.value for e in VolumeKind], ["WORKSPACE", "DATA"])
        self.assertEqual([e.value for e in ResourceSource], ["NEW", "EXISTING"])
        self.assertEqual([e.value for e in VolumePolicy], ["RETAIN", "DELETE"])
        self.assertEqual([e.value for e in Ide], ["jupyter", "vscode", "rstudio"])

    def test_str_enum_compares_and_serializes_as_string(self):
        self.assertEqual(NotebookState.DELETED, "DELETED")
        self.assertEqual(json.dumps({"state": NotebookOperation.NONE}), '{"state": "NONE"}')

    def test_request_models_keep_plain_strings_in_spec(self):
        body = test_notebook.body()
        body.pop("ide", None)                      # 기본값도 문자열로 보관되는지
        for v in body["volumes"]:
            v.pop("source", None)
        spec = Create(**body).model_dump(exclude_none=True)
        self.assertIs(type(spec["ide"]), str)
        self.assertEqual({type(v["kind"]) for v in spec["volumes"]} | {type(v["source"]) for v in spec["volumes"]}, {str})
        self.assertIs(type(Delete(volumePolicies={"code": "DELETE"}).volumePolicies["code"]), str)


if __name__ == "__main__":
    unittest.main()
