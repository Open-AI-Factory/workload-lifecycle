"""볼륨(PVC)에 관한 Notebook 기록 DB 조회."""
from sqlalchemy import select

from app.notebook.enums import NotebookState
from app.notebook.model import Notebook
from app.notebook.volume.assignments import PvcAssignments


def find_pvc_assignments(db, namespace: str, workspace_id: str) -> PvcAssignments:
    """namespace의 Notebook 기록(삭제된 것 포함)에서 PVC별 종류·사용 Notebook을 모은다.
    삭제된 Notebook은 PVC를 점유하지 않은 것으로 본다"""
    kinds, other_workspace_names, notebook_ids, workspace_notebook_ids = {}, set(), {}, []
    for row in db.scalars(select(Notebook).where(Notebook.namespace == namespace)).all():
        in_workspace = row.workspace_id == workspace_id
        if in_workspace:
            workspace_notebook_ids.append(row.id)
        for volume in row.spec["volumes"]:
            if in_workspace:
                kinds[volume["name"]] = volume["kind"]
            else:
                other_workspace_names.add(volume["name"])
            if row.state != NotebookState.DELETED:
                notebook_ids.setdefault(volume["name"], []).append(row.id)
    return PvcAssignments(kinds, other_workspace_names, notebook_ids, workspace_notebook_ids)


def find_assigned_pvc_names(db, namespace: str) -> set[str]:
    """namespace에서 삭제되지 않은 Notebook(중지 포함)이 쓰는 PVC 이름"""
    rows = db.scalars(select(Notebook).where(Notebook.namespace == namespace, Notebook.state != NotebookState.DELETED)).all()
    return {volume["name"] for row in rows for volume in row.spec["volumes"]}
