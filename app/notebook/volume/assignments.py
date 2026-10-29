"""Notebook 기록(DB) 기준 PVC 할당 정보. 볼륨 목록에서 보여줄지·누가 쓰는지 판단에 쓴다."""
from dataclasses import dataclass


@dataclass(frozen=True)
class PvcAssignments:
    """한 워크스페이스에서 본 namespace의 PVC 사용 기록 (삭제된 Notebook 기록 포함)"""
    kinds: dict[str, str]                 # 이 워크스페이스 Notebook이 쓴 PVC 이름 → VolumeKind
    other_workspace_names: set[str]       # 다른 워크스페이스 Notebook이 쓴 PVC 이름
    notebook_ids: dict[str, list[str]]    # PVC 이름 → 이 PVC를 쓰는 삭제되지 않은 Notebook ID (워크스페이스 무관)
    workspace_notebook_ids: list[str]     # 이 워크스페이스의 Notebook ID (응답에 노출해도 되는 ID)

    def is_visible(self, pvc_name: str, is_default_workspace: bool) -> bool:
        """이 워크스페이스 목록에 보여줄 PVC인지. 기록이 없는 PVC(예전에 만든 것 등)는
        다른 워크스페이스 기록에도 없고 기본 워크스페이스일 때만 보여준다"""
        if pvc_name in self.kinds:
            return True
        if pvc_name in self.other_workspace_names:
            return False
        return is_default_workspace

    def kind_of(self, pvc_name: str) -> str | None:
        return self.kinds.get(pvc_name)

    def is_assigned(self, pvc_name: str) -> bool:
        """삭제되지 않은 Notebook(워크스페이스 무관)이 이 PVC를 쓰고 있는지"""
        return bool(self.notebook_ids.get(pvc_name))

    def visible_notebook_ids(self, pvc_name: str) -> list[str]:
        """이 PVC를 쓰는 Notebook 중 이 워크스페이스 것만 (다른 워크스페이스 Notebook ID는 노출하지 않음)"""
        assigned = self.notebook_ids.get(pvc_name, [])
        return [notebook_id for notebook_id in self.workspace_notebook_ids if notebook_id in assigned]
