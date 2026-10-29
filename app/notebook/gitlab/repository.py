"""저장소(GitLab 프로젝트) ↔ Notebook 연결의 DB 조회·잠금."""
from sqlalchemy import select, text

from app.core.db import session
from app.notebook.enums import NotebookState
from app.notebook.gitlab.links import ProjectLinks, project_path_key
from app.notebook.notebook.model import Notebook


class GitLabRepository:
    def lock_project(self, project_path: str) -> None:
        """같은 저장소로 동시에 들어온 생성 요청을 직렬화 (트랜잭션 종료 시 해제)"""
        session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
                        {"key": "notebook-git:" + project_path_key(project_path)})


    def get_project_links(self) -> ProjectLinks:
        """삭제되지 않은 Notebook의 spec.git에서 저장소 경로·프로젝트 ID를 모은다"""
        by_path, by_id = {}, {}
        for row in session.scalars(select(Notebook).where(Notebook.state != NotebookState.DELETED)).all():
            git = row.notebook_spec.git
            if git is None:
                continue
            if git.project_path:
                by_path[project_path_key(git.project_path)] = row.id
            if git.project_id:
                by_id[git.project_id] = row.id
        return ProjectLinks(by_path, by_id)
