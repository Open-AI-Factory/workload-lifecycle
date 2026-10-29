import test_notebook
import unittest
from types import SimpleNamespace as S
from unittest.mock import Mock, patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.core.config import config
from app.gitlab.client import GitLabClient
from app.gitlab.client_exception import GitLabError
from app.gitlab.project import GitLabProject
from app.notebook.gitlab.links import ProjectLinks
from app.notebook.gitlab.repository import GitLabRepository
from app.notebook import gitlab_service, image_service, notebook_service, volume_service
from app.notebook.gitlab.validator import validate_project
from app.notebook.notebook.model import Notebook
from app.notebook.notebook.schema import Create
from app.endpoint.notebook import notebook_router


def notebook(id, path=None, project_id=None, state="RUNNING"):
    git = {k: v for k, v in {"projectPath": path, "projectId": project_id}.items() if v is not None}
    return Notebook(id=id, state=state, spec={"git": git} if git else {})


def project(id, path, default_branch="main", **extra):
    return {"id": id, "name": path.rsplit("/", 1)[-1], "path": path.rsplit("/", 1)[-1], "path_with_namespace": path,
            "default_branch": default_branch, "web_url": "https://git.example.com/" + path, **extra}


class RepositoryListTests(unittest.TestCase):
    def setUp(self):
        self.db, self.api = Mock(), Mock()
        p = patch.object(config, "GITLAB_NAMESPACE_PATH", "default")
        p.start()
        self.addCleanup(p.stop)
        self.enterContext(test_notebook.use_session(self.db))

    def listing(self, notebooks=(), projects=(), search=None):
        self.db.scalars.return_value.all.return_value = list(notebooks)
        self.api.list_group_projects.return_value = list(projects)
        return gitlab_service.list_repositories(search, gitlab=self.api)

    def test_marks_linked_and_empty_repositories(self):
        result = self.listing(
            notebooks=[notebook("nb-a", "default/used"), notebook("nb-b", project_id=3)],
            projects=[project(1, "default/free"), project(2, "default/used"), project(3, "default/renamed"),
                      project(4, "default/empty", default_branch=None)])
        by_path = {r["projectPath"]: r for r in result}
        self.assertEqual(by_path["default/free"]["projectName"], "free")   # 생성 요청에 그대로 넣는 값
        self.assertEqual((by_path["default/free"]["available"], by_path["default/free"]["reasonCode"]), (True, None))
        self.assertEqual((by_path["default/used"]["notebookId"], by_path["default/used"]["reasonCode"]), ("nb-a", "GIT_REPOSITORY_IN_USE"))
        # 저장소 이름이 바뀌어도 프로젝트 ID로 연결을 찾는다
        self.assertEqual(by_path["default/renamed"]["notebookId"], "nb-b")
        self.assertEqual((by_path["default/empty"]["available"], by_path["default/empty"]["reasonCode"]), (False, "GIT_REPOSITORY_EMPTY"))

    def test_pending_deletion_repositories_hidden(self):
        # 실제 응답 형태: GitLab EE 지연 삭제 시 경로에 -deletion_scheduled-<id>가 붙고 marked_for_deletion_* 필드가 채워짐
        result = self.listing(projects=[
            project(1, "default/free"),
            project(2, "default/w-37a8-notebook-test-deletion_scheduled-2", marked_for_deletion_at="2026-10-14"),
            project(4, "default/old-deletion_scheduled-4"),            # 필드가 없어도 경로 패턴으로 판별
            project(5, "default/marked", marked_for_deletion_on="2026-10-20"),
            project(6, "default/my-deletion_scheduled-9")])            # ID가 다르면 일반 이름으로 봄
        self.assertEqual([r["projectName"] for r in result], ["free", "my-deletion_scheduled-9"])

    def test_path_match_is_case_insensitive(self):
        result = self.listing(notebooks=[notebook("nb-a", "Default/Used")], projects=[project(2, "default/used")])
        self.assertFalse(result[0]["available"])

    def test_deleted_notebooks_are_excluded_by_query(self):
        self.listing()
        statement = self.db.scalars.call_args.args[0]
        self.assertIn("DELETED", statement.compile().params.values())

    def test_search_and_group_passed_to_gitlab(self):
        self.listing(search="train")
        self.api.list_group_projects.assert_called_once_with("default", "train")

    def test_gitlab_failure_is_503(self):
        self.api.list_group_projects.side_effect = GitLabError("GITLAB_CONNECTION_FAILED")
        with self.assertRaises(HTTPException) as caught:
            gitlab_service.list_repositories(gitlab=self.api)
        self.assertEqual((caught.exception.status_code, caught.exception.detail), (503, "GITLAB_UNAVAILABLE"))

    def test_invalid_group_config_is_503(self):
        with patch.object(config, "GITLAB_NAMESPACE_PATH", "../x"), self.assertRaises(HTTPException) as caught:
            gitlab_service.list_repositories(gitlab=self.api)
        self.assertEqual(caught.exception.detail, "GITLAB_NAMESPACE_NOT_CONFIGURED")
        self.api.list_group_projects.assert_not_called()


class OneNotebookPerRepositoryTests(unittest.TestCase):
    def setUp(self):
        self.db = Mock()
        self.enterContext(test_notebook.use_session(self.db))

    def check(self, notebooks, path, project_id=None):
        self.db.scalars.return_value.all.return_value = list(notebooks)
        gitlab_service.reserve_project(path, project_id)

    def test_free_repository_passes(self):
        self.check([notebook("nb-a", "default/other")], "default/training")

    def test_linked_by_path_is_conflict(self):
        with self.assertRaises(HTTPException) as caught:
            self.check([notebook("nb-a", "default/training")], "DEFAULT/Training")
        self.assertEqual((caught.exception.status_code, caught.exception.detail), (409, "GIT_REPOSITORY_IN_USE"))

    def test_linked_by_project_id_is_conflict(self):
        with self.assertRaises(HTTPException):
            self.check([notebook("nb-a", "default/old-name", project_id=42)], "default/new-name", 42)

    def test_lock_key_is_case_insensitive(self):
        GitLabRepository().lock_project("Default/Training")
        self.assertEqual(self.db.execute.call_args.args[1], {"key": "notebook-git:default/training"})

    def test_create_rejects_linked_repository_before_insert(self):
        db = Mock()
        db.scalars.return_value.all.return_value = [notebook("nb-a", "default/training")]
        settings = {"NOTEBOOK_NAMESPACE": "test", "NOTEBOOK_WORKSPACE_ENABLED": False, "NOTEBOOK_GIT_IMAGE": "git",
                    "GITLAB_URL": "https://git.example.com", "GITLAB_NAMESPACE_PATH": "default",
                    "GITLAB_NOTEBOOK_TOKEN_ACCESS_LEVEL": 30, "GITLAB_NOTEBOOK_TOKEN_TTL_DAYS": 7}
        patches = [patch.object(config, k, v) for k, v in settings.items()]
        gl = Mock()
        gl.find_project.return_value = {"id": 7, "path_with_namespace": "default/training", "default_branch": "main"}
        patches += [patch.object(image_service, "images", return_value=[{"value": "allowed-image", "ide": "jupyter"}]),
                    patch("app.notebook.gitlab.service.GitLabClient", return_value=gl)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.enterContext(test_notebook.use_session(db))
        with patch.object(volume_service, "prepare_volumes") as validate, self.assertRaises(HTTPException) as caught:
            notebook_service.create(Create(**test_notebook.body({"source": "EXISTING", "projectName": "training"})))
        self.assertEqual(caught.exception.detail, "GIT_REPOSITORY_IN_USE")
        locks = [c.args[1] for c in db.execute.call_args_list]
        self.assertIn({"key": "notebook-git:default/training"}, locks)
        validate.assert_not_called()
        db.add.assert_not_called()
        db.rollback.assert_called_once()    # @transactional: 검증 실패면 롤백


class ValidateProjectTests(unittest.TestCase):
    def test_new_free_name_passes(self):
        validate_project("NEW", None)

    def test_new_taken_name_conflict(self):
        with self.assertRaises(HTTPException) as caught:
            validate_project("NEW", GitLabProject(project(1, "default/repo")))
        self.assertEqual((caught.exception.status_code, caught.exception.detail), (409, "GIT_REPOSITORY_ALREADY_EXISTS"))

    def test_existing_usable_passes(self):
        validate_project("EXISTING", GitLabProject(project(1, "default/repo")))

    def test_existing_rejections(self):
        for p, status, code in [(None, 404, "GIT_REPOSITORY_NOT_FOUND"),
                                (project(1, "default/repo", archived=True), 400, "GIT_REPOSITORY_NOT_ALLOWED"),
                                (project(1, "default/repo", marked_for_deletion_at="2026-10-14"), 400, "GIT_REPOSITORY_NOT_ALLOWED"),
                                (project(1, "default/repo", default_branch=None), 409, "GIT_REPOSITORY_EMPTY")]:
            with self.assertRaises(HTTPException) as caught:
                validate_project("EXISTING", None if p is None else GitLabProject(p))
            self.assertEqual((caught.exception.status_code, caught.exception.detail), (status, code))


class FindProjectTests(unittest.TestCase):
    def test_returns_project_or_none(self):
        gl = Mock()
        gl.find_project.return_value = None
        self.assertIsNone(gitlab_service.find_project("default/repo", gitlab=gl))
        gl.find_project.assert_called_once_with("default/repo")
        gl.find_project.return_value = project(1, "default/repo")
        self.assertEqual(gitlab_service.find_project("default/repo", gitlab=gl).id, 1)

    def test_gitlab_failure_is_unavailable(self):
        gl = Mock()
        gl.find_project.side_effect = GitLabError("GITLAB_CONNECTION_FAILED")
        with self.assertRaises(HTTPException) as caught:
            gitlab_service.find_project("default/repo", gitlab=gl)
        self.assertEqual((caught.exception.status_code, caught.exception.detail), (503, "GITLAB_UNAVAILABLE"))


class GitLabClientListTests(unittest.TestCase):
    def api(self, results):
        api = object.__new__(GitLabClient)
        api.base = "https://git.example.com"
        api.request = Mock(side_effect=results)
        return api

    def statuses(self, *codes):
        calls = []
        def fake(method, url, **kw):
            calls.append((method, url.split("/api/v4")[1], kw.get("json")))
            return S(status_code=codes[len(calls) - 1])
        return calls, patch("app.gitlab.client.requests.request", side_effect=fake)

    def test_allow_developer_push_before_gitlab_default_protection(self):
        # GitLab 기본 보호가 아직 안 걸린 경우: 우리 규칙을 먼저 걸면 이후 기본 보호는 건너뜀
        calls, fake = self.statuses(201)
        with fake:
            self.api([]).allow_developer_push(7, "main")
        self.assertEqual(calls, [("POST", "/projects/7/protected_branches",
                                  {"name": "main", "push_access_level": 30, "merge_access_level": 30, "allow_force_push": False})])

    def test_allow_developer_push_replaces_existing_protection(self):
        calls, fake = self.statuses(409, 204, 201)   # 이미 기본 보호됨 → 삭제 후 다시 생성
        with fake:
            self.api([]).allow_developer_push(7, "release/1.0")
        self.assertEqual([(m, p) for m, p, _ in calls], [
            ("POST", "/projects/7/protected_branches"),
            ("DELETE", "/projects/7/protected_branches/release%2F1.0"),
            ("POST", "/projects/7/protected_branches")])

    def test_allow_developer_push_failures(self):
        for codes in [(403,), (409, 403), (409, 204, 409, 204, 409, 204)]:
            calls, fake = self.statuses(*codes)
            with fake, self.assertRaises(GitLabError) as caught:
                self.api([]).allow_developer_push(7, "main")
            self.assertEqual(caught.exception.code, "GITLAB_BRANCH_PROTECT_FAILED")
            self.assertEqual(len(calls), len(codes))

    def test_paginates_direct_projects_and_excludes_archived(self):
        api = self.api([[project(i, f"default/p{i}") for i in range(100)], [project(100, "default/last")]])
        self.assertEqual(len(api.list_group_projects("default")), 101)
        first = api.request.call_args_list[0].args[1]
        self.assertIn("/groups/default/projects?", first)
        self.assertIn("include_subgroups=false", first)
        self.assertIn("archived=false", first)
        self.assertNotIn("simple=true", first)   # simple 응답에는 marked_for_deletion_* 필드가 없음
        self.assertIn("page=2", api.request.call_args_list[1].args[1])

    def test_search_is_url_encoded(self):
        api = self.api([[]])
        api.list_group_projects("team/a", "my repo")
        self.assertIn("/groups/team%2Fa/projects?", api.request.call_args.args[1])
        self.assertIn("search=my%20repo", api.request.call_args.args[1])

    def test_missing_group_is_empty(self):
        api = self.api([None])
        self.assertEqual(api.list_group_projects("default"), [])
        self.assertTrue(api.request.call_args.kwargs["missing"])

    def test_invalid_response_rejected(self):
        with self.assertRaises(GitLabError):
            self.api([{"message": "x"}]).list_group_projects("default")

    def test_redirected_old_path_is_missing(self):
        # 이름 변경·삭제 예약된 프로젝트의 옛 경로는 GitLab이 301로 /projects/<id>로 보냄
        api = object.__new__(GitLabClient)
        api.base = "https://git.example.com"
        with patch("app.gitlab.client.requests.request", return_value=S(status_code=301)) as request:
            self.assertIsNone(api.find_project("default/notebook-test-001"))
        self.assertFalse(request.call_args.kwargs["allow_redirects"])
        with patch("app.gitlab.client.requests.request", return_value=S(status_code=301)), \
                self.assertRaises(GitLabError):
            api.request("GET", "/projects/1")   # missing=False면 기존처럼 실패

    def test_find_project_by_path(self):
        api = self.api([None])
        self.assertIsNone(api.find_project("default/my repo"))
        self.assertEqual(api.request.call_args.args[1], "/projects/default%2Fmy%20repo")
        self.assertTrue(api.request.call_args.kwargs["missing"])


class RepositoryEndpointTests(unittest.TestCase):
    def test_lists_repositories(self):
        app = FastAPI()
        app.include_router(notebook_router)
        item = {"projectName": "free", "projectId": 1, "name": "free", "projectPath": "default/free", "available": True}
        with patch.object(gitlab_service, "list_repositories", return_value=[item]) as listing:
            response = TestClient(app).get("/api/notebook-repositories?search=fr")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()[0]["projectName"], "free")
        self.assertEqual(listing.call_args.args[0], "fr")


class ProjectLinksTests(unittest.TestCase):
    def test_finds_by_project_id_first_then_case_insensitive_path(self):
        links = ProjectLinks(by_path={"default/repo": "nb-path"}, by_id={7: "nb-id"})
        self.assertEqual(links.notebook_of("default/renamed", 7), "nb-id")    # 이름이 바뀐 저장소도 ID로 찾음
        self.assertEqual(links.notebook_of("Default/Repo", 8), "nb-path")
        self.assertEqual(links.notebook_of("default/repo"), "nb-path")
        self.assertIsNone(links.notebook_of("default/other", 8))


if __name__ == "__main__":
    unittest.main()
