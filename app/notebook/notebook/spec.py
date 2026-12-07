"""DB에 저장된 Notebook spec(JSON 컬럼) 읽기·바꾸기.

spec은 생성 요청(Create)을 검증해 저장한 dict다. 키 이름·필수 여부 해석은 이 클래스들에서만 하고,
쓰는 쪽은 속성으로 읽는다. NotebookCR(k8s/cr.py)·NotebookPvc(volume/pvc.py)와 같은 방식이다.

값을 바꿀 때는 with_* 메서드로 바뀐 값을 담은 새 객체를 만들고, 저장할 때 .raw를 넣는다.
원본 dict는 그대로 두고 새 dict를 만들기 때문에 JSON 컬럼 변경도 감지된다 (Java의 불변 객체 withXxx와 같은 방식).
"""
from dataclasses import dataclass

from app.notebook.gitlab.spec import GitSpec
from app.notebook.volume.spec import VolumeSpec


@dataclass(frozen=True)
class ResourceSpec:
    raw: dict   # spec.resources

    @property
    def cpu(self) -> float:
        return self.raw["cpu"]

    @property
    def cpu_limit(self) -> float:
        """생략하면 요청량과 같다"""
        return self.raw.get("cpuLimit") or self.cpu

    @property
    def memory_gi(self) -> float:
        return self.raw["memoryGi"]

    @property
    def memory_limit_gi(self) -> float:
        """생략하면 요청량과 같다"""
        return self.raw.get("memoryLimitGi") or self.memory_gi

    @property
    def gpu(self) -> int:
        return self.raw["gpu"]

    @property
    def shared_memory(self) -> bool:
        return bool(self.raw["sharedMemory"])


@dataclass(frozen=True)
class NotebookSpec:
    raw: dict   # Notebook.spec

    @property
    def display_name(self) -> str:
        return self.raw["displayName"]

    @property
    def description(self) -> str | None:
        return self.raw.get("description")

    @property
    def ide(self) -> str | None:
        return self.raw.get("ide")

    @property
    def image(self) -> str:
        return self.raw["image"]

    @property
    def resources(self) -> ResourceSpec:
        return ResourceSpec(self.raw["resources"])

    @property
    def volumes(self) -> list[VolumeSpec]:
        return [VolumeSpec(volume) for volume in self.raw.get("volumes") or []]

    @property
    def volume_names(self) -> set[str]:
        return {volume.name for volume in self.volumes}

    @property
    def workspace_volume(self) -> VolumeSpec | None:
        """코드 작업공간(WORKSPACE) 볼륨. 생성 요청 검증상 정확히 하나다"""
        return next((volume for volume in self.volumes if volume.is_workspace), None)

    @property
    def git(self) -> GitSpec | None:
        """Git 연결. 저장하지 않았으면(미리보기 등) None"""
        git = self.raw.get("git")
        return GitSpec(git) if git else None

    @property
    def has_git(self) -> bool:
        """Git 저장소를 연결한 Notebook인지 (spec.git.projectName이 있는지)"""
        git = self.git
        if git is None:
            return False
        return bool(git.project_name)

    @property
    def git_author(self) -> dict | None:
        """Git 커밋 작성자 (name·email·source)"""
        return self.raw.get("gitAuthor")

    @property
    def access_routing_ready(self) -> bool:
        """reconcile이 마지막으로 확인한 접속 경로 준비 여부 (원하는 설정이 아니라 관찰 결과)"""
        return bool(self.raw.get("accessRoutingReady"))

    def with_volumes(self, volumes: list[dict]) -> "NotebookSpec":
        """볼륨 목록을 바꾼 새 spec (검증 후 EXISTING을 실제 PVC 값으로 채운 목록 등)"""
        return NotebookSpec({**self.raw, "volumes": volumes})

    def with_git(self, git: dict) -> "NotebookSpec":
        """Git 연결(spec.git)을 바꾼 새 spec"""
        return NotebookSpec({**self.raw, "git": git})

    def with_git_author(self, git_author: dict) -> "NotebookSpec":
        """Git 커밋 작성자를 바꾼 새 spec"""
        return NotebookSpec({**self.raw, "gitAuthor": git_author})

    def with_access_routing_ready(self, ready: bool) -> "NotebookSpec":
        """접속 경로 준비 여부(reconcile 관찰 결과)를 바꾼 새 spec"""
        return NotebookSpec({**self.raw, "accessRoutingReady": ready})
