"""Notebook 서비스 싱글톤 (kserve·kubeflow·jenkins의 패키지 __init__과 같은 방식).

하위 패키지(notebook·gitlab·volume·image·reconcile) 서비스를 모두 여기에서 만든다. 하위 패키지 __init__은 비워 둔다:
spec·pvc처럼 여러 곳에서 쓰는 모듈이 하위 패키지에 있어, 그 __init__에서 서비스를 import하면 순환 import가 생긴다.
"""
from .gitlab.repository import GitLabRepository
from .gitlab.service import GitLabService
from .image.service import ImageService
from .notebook.repository import NotebookRepository
from .notebook.service import NotebookService
from .reconcile.service import ReconcileService
from .volume.repository import VolumeRepository
from .volume.service import VolumeService

gitlab_service = GitLabService(repo=GitLabRepository())
image_service = ImageService()
volume_service = VolumeService(repo=VolumeRepository())
notebook_service = NotebookService(repo=NotebookRepository(), gitlab_service=gitlab_service,
                                   volume_service=volume_service, image_service=image_service)
reconcile_service = ReconcileService(repo=NotebookRepository())
